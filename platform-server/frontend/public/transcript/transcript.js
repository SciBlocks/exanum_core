/* ===========================================================================
   Transcript renderer. Consumes agent_slapsci.service.protocol Events as plain
   objects and appends DOM. Deliberately dependency-free and host-agnostic: the
   only thing it needs from QtWebEngine is `host` (see setupChannel), and a web
   front-end can supply the same three methods over a WebSocket.

   window.transcript
     push(event)        one protocol Event
     reset()            clear (new session / resumed conversation)
     setTheme(name)     'dark' | 'light'
     setTools(list)     [{name, decision}] — drives the consequence styling
     setWorkdir(path)   for the empty state
   =========================================================================== */

(function () {
  "use strict";

  var stream = document.getElementById("stream");
  var host = null;

  // Tools whose effect outlives the call. The policy decision from the config
  // is layered on top of this (see setTools): anything the config gates is
  // treated as a consequence too, because the user chose to be asked about it.
  var MUTATORS = {
    write_file: 1, edit_file: 1, delete_file: 1, append_to_file: 1,
    insert_after_line: 1, run_command: 1, run_command_background: 1,
    kill_background: 1, fetch_url: 1, crawl_site: 1,
  };
  var decisions = {};

  // Which argument actually says what a call is about. Order matters: a
  // run_command is its command, a read is its path. Showing `args[0]` instead
  // gives you `recursive=false` on half the rows.
  var HEADLINE = [
    "command", "file_path", "path", "url", "pattern", "query", "term",
    "directory", "name", "task", "symbol",
  ];

  var turn = null;      // current .turn section
  var rail = null;      // current .rail inside it
  var rows = {};        // tool_call id -> element, so the result can complete it
  var pending = null;   // the approval card awaiting an answer
  var choice = null;    // the menu card awaiting an answer
  var lastSay = null;   // {node, text} — the prose block last rendered, see onSay

  /* --- utilities --------------------------------------------------------- */

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  /* Adopt the object the embedder answers with. Idempotent and late-callable:
     a client that reconnects hands over a new one, and `ready()` is what tells
     it the page is up — the only handshake there is. */
  function setHost(object) {
    if (!object) return;
    host = object;
    if (typeof host.ready === "function") host.ready();
  }

  function esc(text) {
    return String(text === undefined || text === null ? "" : text)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }

  function atBottom() {
    return window.innerHeight + window.scrollY >= document.body.scrollHeight - 60;
  }

  function append(node) {
    var stick = atBottom();
    (rail || stream).appendChild(node);
    document.body.classList.add("has-content");
    if (stick) window.scrollTo(0, document.body.scrollHeight);
  }

  function ms(value) {
    if (!value && value !== 0) return "";
    return value < 1000 ? Math.round(value) + "ms" : (value / 1000).toFixed(1) + "s";
  }

  function headline(args) {
    if (!args) return "";
    for (var i = 0; i < HEADLINE.length; i++) {
      var key = HEADLINE[i];
      if (args[key] !== undefined && args[key] !== null && args[key] !== "") {
        return String(args[key]);
      }
    }
    var keys = Object.keys(args);
    return keys.length ? keys[0] + "=" + JSON.stringify(args[keys[0]]) : "";
  }

  function isConsequence(name) {
    return !!MUTATORS[name] || (decisions[name] && decisions[name] !== "allow");
  }

  /* --- prose ------------------------------------------------------------- */
  // A deliberately small markdown subset: fenced code, inline code, bold,
  // italic, links, headings, lists, pipe tables, TeX math. Enough for what an
  // agent writes, and small enough to audit — this renders text the model
  // produced, so anything clever here is an injection surface. Everything is
  // escaped first; math goes through KaTeX with `trust: false` (no \href, no
  // \htmlClass), which emits its own escaped markup.
  //
  // Code spans and math are lifted out BEFORE escaping and emphasis, as
  // NUL-delimited placeholders: `a_1 * b_2` would otherwise be italicised, and
  // `$x$` inside backticks would be typeset.

  var held = [];
  function hold(html) { held.push(html); return "\u0000" + (held.length - 1) + "\u0000"; }
  function unhold(html) {
    return html.replace(/\u0000(\d+)\u0000/g, function (_, i) { return held[+i]; });
  }

  function tex(source, display, original) {
    if (!window.katex) return esc(original);          // no bundle: show the source
    try {
      return window.katex.renderToString(source.trim(), {
        displayMode: display, throwOnError: false, trust: false, strict: "ignore",
      });
    } catch (e) {
      return esc(original);
    }
  }

  function liftSpans(text) {
    return text
      .replace(/`([^`\n]+)`/g, function (_, c) { return hold("<code>" + esc(c) + "</code>"); })
      .replace(/\$\$([\s\S]+?)\$\$/g, function (m, s) { return hold(tex(s, true, m)); })
      .replace(/\\\[([\s\S]+?)\\\]/g, function (m, s) { return hold(tex(s, true, m)); })
      .replace(/\\\(([\s\S]+?)\\\)/g, function (m, s) { return hold(tex(s, false, m)); })
      // Pandoc's rule for $…$: no space just inside either dollar, no digit
      // right after the closing one — so "$5 and $10" stays money.
      .replace(/(^|[^\\$\w])\$(?=[^\s$])([^$\n]*?[^\s\\$])\$(?![\d$])/g, function (m, pre, s) {
        return pre + hold(tex(s, false, m.slice(pre.length)));
      });
  }

  function inline(text) {
    return esc(text)
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[\s(])\*([^*\n]+)\*/g, "$1<em>$2</em>")
      .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2">$1</a>');
  }

  /* Pipe tables. `| a | b |` rows around a `|---|:--:|` separator. */

  var TABLE_ROW = /^\s*\|.*\|\s*$/;
  var TABLE_SEP = /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$/;

  function cells(row) {
    return row.trim().replace(/^\|/, "").replace(/\|$/, "").split("|")
      .map(function (c) { return c.trim(); });
  }

  // Some models emit the whole table on ONE line: "| a | b | | :--- | :--- |
  // | 1 | 2 |". Split it back into rows when — and only when — it chunks
  // cleanly into the separator's column count with blank cells between rows.
  function unflattenTable(line) {
    if (!/^\s*\|.*\|\s*\|\s*:?-{3,}/.test(line)) return null;
    var all = cells(line);
    var n = all.indexOf("");
    if (n < 1 || all.length % (n + 1) !== n) return null;
    var rows = [];
    for (var k = 0; k < all.length; k += n + 1) {
      if (k + n < all.length && all[k + n] !== "") return null;
      rows.push("| " + all.slice(k, k + n).join(" | ") + " |");
    }
    return rows.length >= 2 && TABLE_SEP.test(rows[1]) ? rows : null;
  }

  function table(rows) {
    var align = cells(rows[1]).map(function (c) {
      var l = c.charAt(0) === ":", r = c.charAt(c.length - 1) === ":";
      return l && r ? "center" : r ? "right" : l ? "left" : "";
    });
    var row = function (r, tag) {
      return "<tr>" + cells(r).map(function (c, j) {
        var a = align[j] ? ' style="text-align:' + align[j] + '"' : "";
        return "<" + tag + a + ">" + inline(c) + "</" + tag + ">";
      }).join("") + "</tr>";
    };
    var html = '<div class="table"><table><thead>' + row(rows[0], "th") + "</thead><tbody>";
    for (var k = 2; k < rows.length; k++) html += row(rows[k], "td");
    return html + "</tbody></table></div>";
  }

  function markdown(text) {
    var out = [];
    held = [];
    var blocks = String(text).split(/```/);
    for (var b = 0; b < blocks.length; b++) {
      if (b % 2 === 1) {
        var body = blocks[b].replace(/^[^\n]*\n/, "");   // drop the language tag
        out.push("<pre><code>" + esc(body.replace(/\n$/, "")) + "</code></pre>");
        continue;
      }
      var lines = liftSpans(blocks[b]).split("\n");
      var para = [], list = null;
      var flush = function () {
        // A single newline is a line break: models lay out "Key : value" lists
        // one per line without bullets, and CommonMark would run them together.
        if (para.length) { out.push("<p>" + para.map(inline).join("<br>") + "</p>"); para = []; }
      };
      var closeList = function () {
        if (list) { out.push("</" + list + ">"); list = null; }
      };
      for (var i = 0; i < lines.length; i++) {
        var line = lines[i];
        var heading = /^(#{1,3})\s+(.*)$/.exec(line);
        var bullet = /^\s*[-*]\s+(.*)$/.exec(line);
        var numbered = /^\s*\d+[.)]\s+(.*)$/.exec(line);
        var flat = TABLE_ROW.test(line) ? unflattenTable(line) : null;
        if (flat) {
          flush(); closeList();
          out.push(table(flat));
        } else if (TABLE_ROW.test(line) && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1])) {
          flush(); closeList();
          var rows = [line, lines[i + 1]];
          for (i += 2; i < lines.length && TABLE_ROW.test(lines[i]); i++) rows.push(lines[i]);
          i--;
          out.push(table(rows));
        } else if (heading) {
          flush(); closeList();
          out.push("<h" + heading[1].length + ">" + inline(heading[2]) + "</h" + heading[1].length + ">");
        } else if (bullet || numbered) {
          flush();
          var want = bullet ? "ul" : "ol";
          if (list !== want) { closeList(); out.push("<" + want + ">"); list = want; }
          out.push("<li>" + inline((bullet || numbered)[1]) + "</li>");
        } else if (!line.trim()) {
          flush(); closeList();
        } else {
          closeList();
          para.push(line);
        }
      }
      flush(); closeList();
    }
    return unhold(out.join(""));
  }

  /* --- diff -------------------------------------------------------------- */

  function renderDiff(target, diff) {
    var lines = String(diff).split("\n");
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i];
      var cls = "";
      if (line.indexOf("+++") === 0 || line.indexOf("---") === 0) cls = "d-meta";
      else if (line.charAt(0) === "+") cls = "d-add";
      else if (line.charAt(0) === "-") cls = "d-del";
      else if (line.indexOf("@@") === 0) cls = "d-hunk";
      var row = el("div", cls, line || " ");
      target.appendChild(row);
    }
  }

  /* --- turns ------------------------------------------------------------- */

  /* Events restored from the journal by /resume. They render like any others,
     but marked — and never interactive: the approval one of them carries was
     answered in another process, and its future is long gone. */
  var replay = false;

  function setReplay(on) {
    on = !!on;
    if (on === replay) return;
    // Close the open section on BOTH edges, so a restored transcript and the
    // live work that follows it never share one turn — and so the "resumed"
    // notice that comes right after the replay is not dimmed with it.
    turn = null;
    rail = null;
    replay = on;
  }

  function startTurn() {
    turn = el("section", "turn" + (replay ? " is-replay" : ""));
    rail = null;
    rows = {};
    // Per-turn: the answer only ever repeats within the turn that produced it.
    lastSay = null;
    stream.appendChild(turn);
    document.body.classList.add("has-content");
  }

  function ensureRail() {
    if (!turn) startTurn();
    if (!rail) {
      rail = el("div", "rail");
      turn.appendChild(rail);
    }
    return rail;
  }

  function step(cls) {
    var node = el("div", "step " + cls);
    ensureRail();
    return node;
  }

  /* --- event handlers ---------------------------------------------------- */

  function onUser(event) {
    startTurn();
    var node = el("div", "you", event.text || "");
    turn.appendChild(node);
    if (atBottom()) window.scrollTo(0, document.body.scrollHeight);
  }

  function onThinking(event) {
    var node = step("");
    var details = el("details", "think");
    var summary = el("summary", null, "✻ thinking");
    var body = el("div", "body", event.thinking || "");
    details.appendChild(summary);
    details.appendChild(body);
    node.appendChild(details);
    append(node);
  }

  function onToolCall(event) {
    var call = event.tool_call || {};
    var consequence = isConsequence(call.name);
    var node = step("tool is-running" + (consequence ? " is-consequence" : ""));

    var details = el("details", null);
    var head = el("summary", "tool-head");
    if (event.agent) head.appendChild(el("span", "agent-tag", event.agent));
    head.appendChild(el("span", "tool-name", call.name || "?"));
    head.appendChild(el("span", "tool-arg", headline(call.args)));
    head.appendChild(el("span", "tool-meta", ""));
    details.appendChild(head);

    var body = el("div", "tool-body");
    var args = el("div", "tool-args");
    Object.keys(call.args || {}).forEach(function (key) {
      var line = el("div");
      line.appendChild(el("b", null, key + " = "));
      line.appendChild(document.createTextNode(String(call.args[key])));
      args.appendChild(line);
    });
    body.appendChild(args);
    details.appendChild(body);
    node.appendChild(details);

    if (call.id) rows[call.id] = node;
    append(node);
  }

  function onToolResult(event) {
    var result = event.tool_result || {};
    var node = rows[result.call_id];
    if (!node) {                     // a result whose call we never saw
      // Same shape as a call card, so the output stays inside a collapsed
      // <details>. A bare <pre> here showed every orphaned result open.
      node = step("tool");
      var orphan = el("details", null);
      var orphanHead = el("summary", "tool-head");
      orphanHead.appendChild(el("span", "tool-name", result.name || "tool"));
      orphanHead.appendChild(el("span", "tool-arg", ""));
      orphanHead.appendChild(el("span", "tool-meta", ""));
      orphan.appendChild(orphanHead);
      orphan.appendChild(el("div", "tool-body"));
      node.appendChild(orphan);
      append(node);
    }
    node.classList.remove("is-running");

    var meta = node.querySelector(".tool-meta");
    if (meta) {
      meta.textContent = result.ok ? ms(result.duration_ms) : "failed";
      if (!result.ok) meta.classList.add("tool-err");
    }

    // Successful output goes INSIDE the card, which is collapsed: thirty calls
    // with their output inline is a wall nobody reads.
    var body = node.querySelector(".tool-body") || node;
    if (result.ok && result.result) {
      var out = el("pre", "tool-out", result.result);
      body.appendChild(out);

      // A cut result MUST say it was cut. `result` is already bounded to
      // MAX_RESULT_CHARS for the wire, so without this a file simply ends
      // mid-sentence and a reader takes the truncation for the content — which
      // is how somebody concludes a tool returned a broken document. The whole
      // text travels on the same event as `full` whenever it was oversized, so
      // there is nothing to fetch: the button swaps it in.
      if (result.truncated) {
        var total = result.total_chars || 0;
        var shown = (result.result || "").length;
        var more = el("button", "spill");
        more.textContent =
          "shown: " + shown + " of " + total + " characters — show all";
        more.addEventListener("click", function () {
          if (result.full) {
            out.textContent = result.full;
            more.remove();
          } else if (result.spill_path && host) {
            host.openPath(result.spill_path);
          }
        });
        body.appendChild(more);
      }
    }

    // Two things must NOT be behind a click, because they are the reason you
    // would have clicked: what went wrong, and where the full output went.
    if (!result.ok) {
      node.classList.add("is-failed");
      node.appendChild(el("pre", "tool-out tool-err", result.error || "error"));
    }
    if (result.spill_path) {
      var open = el("button", "spill");
      open.appendChild(document.createTextNode("full output — "));
      open.appendChild(el("b", null, result.spill_path));
      open.addEventListener("click", function () {
        if (host) host.openPath(result.spill_path);
      });
      node.appendChild(open);
    }
  }

  function onApproval(event) {
    var req = event.approval || {};
    var node = step("ask-step is-consequence");
    var card = el("div", "ask");
    card.dataset.request = req.id;

    var head = el("div", "ask-head");
    head.appendChild(el("span", "ask-label", "needs you"));
    head.appendChild(el("span", "ask-tool", req.tool || ""));
    if (req.path) head.appendChild(el("span", "ask-path", req.path));
    card.appendChild(head);

    if (req.risk_reason) card.appendChild(el("div", "ask-why", "⚠ " + req.risk_reason));
    if (req.warning) card.appendChild(el("div", "ask-warn", "⚠ " + req.warning));

    var preview = el("pre", "ask-preview");
    if (req.diff) {
      renderDiff(preview, req.diff);
    } else if (req.content) {
      preview.classList.add("is-wrapped");
      preview.textContent = req.content;
    } else if (req.kind === "delete") {
      preview.classList.add("is-wrapped");
      preview.textContent = "This file will be deleted.";
    } else {
      preview.classList.add("is-wrapped");
      preview.textContent = Object.keys(req.args || {})
        .map(function (k) { return k + " = " + req.args[k]; })
        .join("\n");
    }
    card.appendChild(preview);

    if (replay) {
      // A restored approval is a record, not a question. No buttons, and above
      // all no `pending` — that global is what the y/n/a/m keys answer, and
      // arming it here would send an approve for a request id nothing holds.
      // The APPROVAL_RESOLVED that follows in the journal still finds the card
      // by data-request and stamps the verdict on it.
      node.appendChild(card);
      append(node);
      return;
    }

    var actions = el("div", "ask-actions");
    var feedbackRow = el("div", "ask-feedback");
    var input = el("input");
    input.type = "text";
    input.placeholder = "What should it do instead?";

    function answer(action, feedback) {
      if (!pending || pending.card !== card) return;
      if (host) host.approve(req.id, action, feedback || "");
      pending = null;
      var railNode = card.closest(".rail");
      if (railNode) railNode.classList.remove("is-waiting");
    }

    var yes = el("button", "btn btn-go");
    yes.appendChild(document.createTextNode("Approve"));
    yes.appendChild(el("kbd", null, "y"));
    yes.addEventListener("click", function () { answer("approve"); });

    var all = el("button", "btn");
    all.appendChild(document.createTextNode("Approve all this session"));
    all.appendChild(el("kbd", null, "a"));
    all.addEventListener("click", function () { answer("approve_all"); });

    var no = el("button", "btn");
    no.appendChild(document.createTextNode("Reject"));
    no.appendChild(el("kbd", null, "n"));
    no.addEventListener("click", function () { answer("reject"); });

    var instead = el("button", "btn");
    instead.appendChild(document.createTextNode("Say what to do instead"));
    instead.appendChild(el("kbd", null, "m"));
    instead.addEventListener("click", function () {
      feedbackRow.classList.add("is-open");
      input.focus();
    });

    actions.appendChild(yes);
    actions.appendChild(all);
    actions.appendChild(no);
    actions.appendChild(instead);
    card.appendChild(actions);

    var send = el("button", "btn", "Send");
    send.addEventListener("click", function () {
      var text = input.value.trim();
      if (text) answer("feedback", text);
    });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); send.click(); }
    });
    feedbackRow.appendChild(input);
    feedbackRow.appendChild(send);
    card.appendChild(feedbackRow);

    node.appendChild(card);
    append(node);
    ensureRail().classList.add("is-waiting");
    pending = { id: req.id, card: card, answer: answer, input: input };
    yes.focus();
  }

  function onApprovalResolved(event) {
    var decision = event.decision || {};
    var card = document.querySelector('.ask[data-request="' + decision.request_id + '"]');
    if (!card) return;
    var approved = decision.action === "approve" || decision.action === "approve_all";
    var verdict = el("div", "verdict " + (approved ? "is-yes" : "is-no"));
    var label = {
      approve: "approved", approve_all: "approved — and all others this session",
      reject: "rejected", skip: "skipped", feedback: "rejected with an instruction",
    }[decision.action] || decision.action;
    verdict.appendChild(el("b", null, approved ? "✓ " : "✗ "));
    verdict.appendChild(document.createTextNode(label));
    if (decision.feedback) {
      verdict.appendChild(document.createTextNode(": " + decision.feedback));
    }
    var step = card.parentNode;
    step.classList.remove("is-consequence");
    step.replaceChild(verdict, card);
    if (pending && pending.id === decision.request_id) pending = null;
    var railNode = step.closest(".rail");
    if (railNode) railNode.classList.remove("is-waiting");
  }

  /* --- choices ----------------------------------------------------------
     A menu. Same round trip as an approval — a request event, an answer
     command — and rendered the same way here: a card that becomes a verdict
     line once answered, and is inert when replayed. What differs is who may
     ask: `origin === "agent"` means the model put this on screen mid-turn, and
     the label says so. Nothing else about the rendering changes, because the
     question is the same kind of thing. */

  function onChoice(event) {
    var req = event.choice || {};
    var options = req.options || [];
    var node = step("choice-step" + (req.origin === "agent" ? " is-consequence" : ""));
    var card = el("div", "choice");
    card.dataset.choice = req.id;

    var head = el("div", "choice-head");
    head.appendChild(el("span", "choice-label",
      req.origin === "agent" ? "the agent asks" : "choose"));
    if (req.prompt) head.appendChild(el("span", "choice-prompt", req.prompt));
    card.appendChild(head);

    var list = el("div", "choice-list");
    var cursor = Math.min(Math.max(req.default || 0, 0), options.length - 1);
    var picked = {};
    var rowsEls = [];

    function paint() {
      for (var i = 0; i < rowsEls.length; i++) {
        rowsEls[i].classList.toggle("is-cursor", i === cursor && !replay);
        rowsEls[i].classList.toggle("is-on", !!picked[i]);
      }
    }

    function answer(values, cancelled) {
      if (!choice || choice.id !== req.id) return;
      if (host) host.choose(req.id, JSON.stringify(values || []), !!cancelled);
      choice = null;
    }

    function activate(index) {
      if (options[index].disabled) return;
      if (req.multi) {
        picked[index] = !picked[index];
        cursor = index;
        paint();
        return;
      }
      answer([options[index].value], false);
    }

    options.forEach(function (option, index) {
      var row = el("button", "choice-row" + (option.disabled ? " is-off" : ""));
      row.appendChild(el("span", "choice-key", req.multi ? "◻" : String(index + 1)));
      row.appendChild(el("span", "choice-text", option.label || option.value));
      if (option.description) {
        row.appendChild(el("span", "choice-desc", option.description));
      }
      if (!replay && !option.disabled) {
        row.addEventListener("click", function () { activate(index); });
        row.addEventListener("mouseenter", function () { cursor = index; paint(); });
      }
      list.appendChild(row);
      rowsEls.push(row);
    });
    card.appendChild(list);
    node.appendChild(card);

    if (replay) {
      // Answered in another process: no handlers, and above all no `choice` —
      // that global is what the arrow keys drive, and arming it here would send
      // an answer for a request nothing is waiting on.
      append(node);
      paint();
      return;
    }

    var actions = el("div", "choice-actions");
    if (req.multi) {
      var confirm = el("button", "btn btn-go");
      confirm.appendChild(document.createTextNode("Confirm"));
      confirm.appendChild(el("kbd", null, "enter"));
      confirm.addEventListener("click", function () {
        var values = [];
        for (var i = 0; i < options.length; i++) {
          if (picked[i]) values.push(options[i].value);
        }
        if (!values.length) values = [options[cursor].value];
        answer(values, false);
      });
      actions.appendChild(confirm);
    }
    if (req.cancellable !== false) {
      var skip = el("button", "btn");
      skip.appendChild(document.createTextNode("Cancel"));
      skip.appendChild(el("kbd", null, "esc"));
      skip.addEventListener("click", function () { answer([], true); });
      actions.appendChild(skip);
    }
    if (actions.childNodes.length) card.appendChild(actions);

    append(node);
    paint();
    choice = {
      id: req.id,
      multi: !!req.multi,
      cancellable: req.cancellable !== false,
      count: options.length,
      move: function (step) {
        if (!options.length) return;
        var next = cursor;
        for (var i = 0; i < options.length; i++) {
          next = (next + step + options.length) % options.length;
          if (!options[next].disabled) break;
        }
        cursor = next;
        paint();
      },
      activate: activate,
      toggle: function () { activate(cursor); },
      confirm: function () {
        if (!req.multi) { activate(cursor); return; }
        var values = [];
        for (var i = 0; i < options.length; i++) {
          if (picked[i]) values.push(options[i].value);
        }
        if (!values.length) values = [options[cursor].value];
        answer(values, false);
      },
      cancel: function () { if (req.cancellable !== false) answer([], true); },
    };
  }

  function onChoiceResolved(event) {
    var response = event.chosen || {};
    var card = document.querySelector('.choice[data-choice="' + response.request_id + '"]');
    if (choice && choice.id === response.request_id) choice = null;
    if (!card) return;
    var labels = [];
    var options = (event.choice || {}).options || [];
    (response.values || []).forEach(function (value) {
      var match = null;
      for (var i = 0; i < options.length; i++) {
        if (options[i].value === value) { match = options[i]; break; }
      }
      labels.push(match ? (match.label || match.value) : value);
    });
    var verdict = el("div", "verdict " + (response.cancelled ? "is-no" : "is-yes"));
    verdict.appendChild(el("b", null, response.cancelled ? "✗ " : "❯ "));
    verdict.appendChild(document.createTextNode(
      response.cancelled
        ? (response.reason || "cancelled")
        : (labels.join(", ") || "nothing")
    ));
    var host_step = card.parentNode;
    host_step.classList.remove("is-consequence");
    host_step.replaceChild(verdict, card);
  }

  /* The final answer arrives TWICE: once as ASSISTANT_TEXT (the model's prose
     for that iteration) and again on TURN_ENDED (the run's return value). They
     are the same string, and rendering both printed the answer twice — the
     "agent replies to itself" duplication the console renderer avoids by
     ignoring ASSISTANT_TEXT outright.

     That fix is not available here: the narration written *alongside* a tool
     call comes on ASSISTANT_TEXT too, and dropping it would lose the reasoning
     between the calls. So the repeat is caught by value, and the block already
     on screen is promoted to is-final rather than replaced — same result, no
     second node, and the closing prose keeps its styling. */
  function onSay(event, final) {
    var text = event.text || "";
    if (final && lastSay && lastSay.text === text) {
      lastSay.node.classList.add("is-final");
      lastSay = null;
      return;
    }
    var node = step("");
    var say = el("div", "say" + (final ? " is-final" : ""));
    say.innerHTML = markdown(text);
    node.appendChild(say);
    append(node);
    lastSay = final ? null : { node: say, text: text };
  }

  /* Tokens billed by one call to the model.

     Deliberately NOT drawn in the stream. There is one of these per LLM round
     trip — several per turn as soon as tools are involved — and a line each
     would bury the conversation under its own meter. What the page does instead
     is keep the running total where an embedder can read it, and hand it over
     to a host that wants to draw a counter. The chrome for that belongs to the
     embedder: this page is the stream and nothing else. */
  function onUsage(event) {
    var usage = event.usage;
    if (!usage) return;
    window.transcript.usage = usage;
    /* Stringified like every other host call: QWebChannel carries primitives,
       not objects. */
    if (host && typeof host.usage === "function") host.usage(JSON.stringify(usage));
  }

  function onSystem(event, cls, text) {
    var node = step("");
    node.appendChild(el("div", "sys " + cls, text));
    append(node);
  }

  /* --- entry point ------------------------------------------------------- */

  function onSessionReady(event) {
    // The page configures itself from the event rather than waiting to be told
    // by native chrome: a browser front-end has no window to do it, and the
    // desktop one would then be the only thing keeping this view working.
    var data = event.data || {};
    if (data.tools) window.transcript.setTools(data.tools);
    if (data.workdir) window.transcript.setWorkdir(data.workdir);
  }

  function push(event) {
    setReplay(event.replayed);
    switch (event.type) {
      case "session_ready":    onSessionReady(event); break;
      case "turn_started":                       break;   // the user line opens it
      case "user_message":     onUser(event);    break;
      case "thinking":         onThinking(event); break;
      case "tool_call":        onToolCall(event); break;
      case "tool_result":      onToolResult(event); break;
      case "approval_requested": onApproval(event); break;
      case "approval_resolved":  onApprovalResolved(event); break;
      case "choice_requested": onChoice(event); break;
      case "choice_resolved":  onChoiceResolved(event); break;
      case "assistant_text":   onSay(event, false); break;
      case "usage":            onUsage(event);   break;
      case "turn_ended":
        if (event.data && event.data.cancelled) {
          onSystem(event, "is-stop", "⚡ stopped — back to you");
        } else if (event.data && event.data.failed) {
          // The error itself already arrived as an ERROR event.
        } else if (event.text) {
          onSay(event, true);
        }
        break;
      case "notice":           onSystem(event, "", event.text || ""); break;
      case "error":            onSystem(event, "is-error", event.error || ""); break;
      default: break;
    }
  }

  /* Keyboard shortcuts for the pending approval. Only when the transcript has
     focus and the caret is not in the feedback field — this must never swallow
     a keystroke meant for text. */
  document.addEventListener("keydown", function (e) {
    if (e.target && e.target.tagName === "INPUT") return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;

    /* An open menu takes the keyboard first: it is the more recent question,
       and the two cannot both be waiting on the same client anyway. */
    if (choice) {
      if (e.key === "ArrowDown") { e.preventDefault(); choice.move(1); return; }
      if (e.key === "ArrowUp") { e.preventDefault(); choice.move(-1); return; }
      if (e.key === "Enter") { e.preventDefault(); choice.confirm(); return; }
      if (e.key === "Escape") { e.preventDefault(); choice.cancel(); return; }
      if (e.key === " " && choice.multi) { e.preventDefault(); choice.toggle(); return; }
      if (/^[1-9]$/.test(e.key)) {
        var index = parseInt(e.key, 10) - 1;
        if (index < choice.count) { e.preventDefault(); choice.activate(index); }
        return;
      }
      return;
    }

    if (!pending) return;
    var key = e.key.toLowerCase();
    if (key === "y") { e.preventDefault(); pending.answer("approve"); }
    else if (key === "a") { e.preventDefault(); pending.answer("approve_all"); }
    else if (key === "n") { e.preventDefault(); pending.answer("reject"); }
    else if (key === "m") {
      e.preventDefault();
      pending.card.querySelector(".ask-feedback").classList.add("is-open");
      pending.input.focus();
    }
  });

  window.transcript = {
    push: push,
    /* Last USAGE seen, totals included — null until the first model call, and
       null it stays with a provider that reports no usage at all. An embedder
       reads this rather than being told zero, so "not measured" and "measured
       zero" do not render the same. */
    usage: null,
    reset: function () {
      stream.innerHTML = "";
      var empty = el("div", "empty");
      empty.appendChild(el("p", "empty-line", "no turn yet"));
      var hint = el("p", "empty-hint");
      hint.appendChild(document.createTextNode("Ask the agent to do something in "));
      hint.appendChild(el("span", "workdir", window.__workdir || "the workspace"));
      hint.appendChild(document.createTextNode("."));
      empty.appendChild(hint);
      stream.appendChild(empty);
      document.body.classList.remove("has-content");
      turn = null; rail = null; rows = {}; pending = null; choice = null; lastSay = null;
    },
    setTheme: function (name) {
      document.documentElement.setAttribute("data-theme", name);
    },
    setTools: function (tools) {
      decisions = {};
      (tools || []).forEach(function (t) { decisions[t.name] = t.decision; });
    },
    setWorkdir: function (path) {
      window.__workdir = path;
      var node = document.getElementById("empty-workdir");
      if (node) node.textContent = path;
    },
    setHost: setHost,
  };

  /* --- the handle on the application ------------------------------------
     The page needs exactly one object, with `approve`, `choose`, `openPath`
     and `ready`. Where it comes from is the embedder's business, and there are
     three shapes of embedder — so this is the one place that knows about any
     of them, and none of them is privileged:

     - **Qt** resolves it asynchronously through QWebChannel;
     - **Android** injects it synchronously: `addJavascriptInterface(obj,
       "agentHost")` has already put it on `window` by the time this runs, so
       there is nothing to wait for;
     - **a browser** builds its own — a WebSocket wrapper, say — and calls
       `window.transcript.setHost(obj)` once it is ready.

     Before this, only the first existed, and a WebView front-end had to patch
     the file to say so. Patching a shared asset is how a fork starts. */

  if (typeof QWebChannel !== "undefined" && window.qt && window.qt.webChannelTransport) {
    new QWebChannel(window.qt.webChannelTransport, function (channel) {
      setHost(channel.objects.host);
    });
  } else if (window.agentHost) {
    setHost(window.agentHost);
  }
})();
