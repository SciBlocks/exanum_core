export function HtmlFrame({ text }: { text: string }) {
  // sandbox without allow-same-origin -> null origin, no access to our cookies.
  return (
    <iframe
      className="renderer-iframe"
      sandbox="allow-scripts allow-forms allow-popups"
      srcDoc={text}
      title="html-preview"
    />
  );
}
