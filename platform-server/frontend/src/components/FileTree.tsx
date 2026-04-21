import { useEffect, useMemo, useState } from "react";
import { Tree } from "react-arborist";
import type { NodeApi, NodeRendererProps } from "react-arborist";
import { apiFetch } from "../auth";
import { useSession } from "../session";

type RawNode = {
  name: string;
  path: string;
  is_dir: boolean;
  size?: number;
  children?: RawNode[];
  truncated?: boolean;
};

type TreeNode = {
  id: string;
  name: string;
  isDir: boolean;
  size?: number;
  children?: TreeNode[];
};

function adapt(n: RawNode): TreeNode {
  const id = n.path || "__root__";
  if (n.is_dir) {
    return {
      id,
      name: n.name || "/",
      isDir: true,
      children: (n.children ?? []).map(adapt),
    };
  }
  return { id, name: n.name || id, isDir: false, size: n.size };
}

export function FileTree({
  onSelect,
}: {
  onSelect: (path: string, name: string) => void;
}) {
  const { session, workspaceVersion, bumpWorkspace } = useSession();
  const [root, setRoot] = useState<RawNode | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!session) return;
    let cancel = false;
    (async () => {
      setLoading(true);
      setErr(null);
      try {
        const r = await apiFetch(
          `/sessions/${session.session_id}/workspace/tree`,
        );
        if (!r.ok) throw new Error(await r.text());
        const data = (await r.json()) as RawNode;
        if (!cancel) setRoot(data);
      } catch (e) {
        if (!cancel) setErr(String(e));
      } finally {
        if (!cancel) setLoading(false);
      }
    })();
    return () => {
      cancel = true;
    };
  }, [session, workspaceVersion]);

  const children = useMemo<TreeNode[]>(() => {
    if (!root) return [];
    return (root.children ?? []).map(adapt);
  }, [root]);

  if (!session) return null;

  return (
    <div className="file-tree">
      <div className="file-tree-header">
        <span className="file-tree-title">/workspace</span>
        <button
          className="icon-btn"
          title="rafraîchir"
          onClick={() => bumpWorkspace()}
          disabled={loading}
        >
          ↻
        </button>
      </div>
      {err && <div className="alert error" style={{ margin: "8px" }}>{err}</div>}
      <div className="file-tree-body">
        {children.length === 0 && !loading && !err && (
          <div className="file-tree-empty">
            (vide — les outils du chat déposeront des fichiers ici)
          </div>
        )}
        <Tree
          data={children}
          openByDefault={false}
          width="100%"
          height={600}
          rowHeight={24}
          indent={16}
          paddingTop={6}
          paddingBottom={6}
          onSelect={(nodes: NodeApi<TreeNode>[]) => {
            const n = nodes[0];
            if (!n || n.data.isDir) return;
            onSelect(n.id, n.data.name);
          }}
        >
          {FileNode}
        </Tree>
      </div>
    </div>
  );
}

function FileNode({ node, style, dragHandle }: NodeRendererProps<TreeNode>) {
  const isDir = node.data.isDir;
  return (
    <div
      style={style}
      ref={dragHandle}
      className={`tree-row ${node.isSelected ? "selected" : ""}`}
      onClick={() => {
        if (isDir) node.toggle();
        else node.select();
      }}
    >
      <span className="tree-chevron">
        {isDir ? (node.isOpen ? "▾" : "▸") : ""}
      </span>
      <span className="tree-icon">{isDir ? "📁" : "📄"}</span>
      <span className="tree-name">{node.data.name}</span>
      {!isDir && node.data.size !== undefined && (
        <span className="tree-size">{formatSize(node.data.size)}</span>
      )}
    </div>
  );
}

function formatSize(n: number): string {
  if (n < 1024) return `${n}`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)}k`;
  return `${(n / (1024 * 1024)).toFixed(1)}M`;
}
