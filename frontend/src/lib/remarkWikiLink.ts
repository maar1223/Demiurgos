import type { Root, RootContent, Text } from "mdast";

const WIKILINK_RE = /\[\[([^\]\:;]+)\]\]/g;

/**
 * Custom remark plugin that parses `[[Name]]` and portable
 * `[[target|Label]]` wikilinks in Markdown body text.
 *
 * Transforms matched wikilinks into standard `link` MDAST nodes with a
 * `wiki://<target>` URL scheme and the display label as the link text.
 * react-markdown renders these as `<a>` tags, and the MarkdownViewer's custom
 * `a` component handler intercepts `wiki://` hrefs to render the WikiLink
 * atom (resolving the target and displaying the label).
 *
 * Regex explicitly rejects colons (`:`) and semicolons (`;`) per spec WR4
 * to avoid false positives on frontmatter formats like `[[Ver ficha: X]]`.
 *
 * Code blocks and inline code are naturally skipped — they have `value`
 * strings, not `children` arrays, so the tree walker never enters them.
 */
export function remarkWikiLink() {
  return (tree: Root) => {
    transformNode(tree);
  };
}

/** Split a wikilink body into its target and display label. */
function parseWikilink(inner: string): { target: string; label: string } {
  const pipe = inner.indexOf("|");
  const target = (pipe >= 0 ? inner.slice(0, pipe) : inner).trim();
  const rawLabel = (pipe >= 0 ? inner.slice(pipe + 1) : inner).trim();
  return { target, label: rawLabel || target };
}

function transformNode(node: { children?: unknown[] }): void {
  if (!node.children || !Array.isArray(node.children)) return;

  const newChildren: RootContent[] = [];
  for (const child of node.children as RootContent[]) {
    if (child.type === "text") {
      newChildren.push(...splitWikilinks(child as Text));
    } else {
      if ("children" in child && Array.isArray(child.children)) {
        transformNode(child as { children?: unknown[] });
      }
      newChildren.push(child);
    }
  }
  node.children = newChildren;
}

function splitWikilinks(textNode: Text): RootContent[] {
  const value = textNode.value;
  const result: RootContent[] = [];
  let lastIndex = 0;

  // Fresh regex instance to avoid stale lastIndex across calls
  const regex = new RegExp(WIKILINK_RE.source, "g");
  let match: RegExpExecArray | null;

  while ((match = regex.exec(value)) !== null) {
    // Text before the match
    if (match.index > lastIndex) {
      result.push({
        type: "text",
        value: value.slice(lastIndex, match.index),
      });
    }

    // Wikilink becomes a standard link node with wiki:// URL scheme. The
    // target travels in the URL; the visible label is the link text.
    const { target, label } = parseWikilink(match[1]);
    result.push({
      type: "link",
      url: `wiki://${target}`,
      title: null,
      children: [
        {
          type: "text",
          value: label,
        },
      ],
    });

    lastIndex = match.index + match[0].length;
  }

  // Trailing text after last match
  if (lastIndex < value.length) {
    result.push({
      type: "text",
      value: value.slice(lastIndex),
    });
  }

  return result.length > 0 ? result : [textNode];
}
