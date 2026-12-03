export type Token = { kind: "kw" | "str" | "com" | "num" | "text"; text: string };

const KEYWORDS = new Set(
  "def class return assert import from as with if elif else for in while try except finally raise pass None True False and or not is lambda yield async await".split(
    " ",
  ),
);

// Sticky rules tried in order at each position; strings run to their close or end of input.
const RULES: [Token["kind"], RegExp][] = [
  ["com", /#[^\n]*/y],
  ["str", /[rbfuRBFU]{0,2}(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\[\s\S]|[^"\\])*(?:"|$)|'(?:\\[\s\S]|[^'\\])*(?:'|$))/y],
  ["num", /\d[\d_]*(?:\.\d+)?/y],
  ["text", /\w+/y], // identifiers; promoted to kw below
];

/** Splits Python source into highlight tokens; their texts concatenate back to `src`. */
export function tokenizePython(src: string): Token[] {
  const out: Token[] = [];
  let i = 0;
  while (i < src.length) {
    let kind: Token["kind"] = "text";
    let text = src[i];
    for (const [k, re] of RULES) {
      re.lastIndex = i;
      const m = re.exec(src);
      if (m && m[0]) {
        kind = k === "text" && KEYWORDS.has(m[0]) ? "kw" : k;
        text = m[0];
        break;
      }
    }
    i += text.length;
    const last = out.at(-1);
    if (kind === "text" && last?.kind === "text") last.text += text;
    else out.push({ kind, text });
  }
  return out;
}
