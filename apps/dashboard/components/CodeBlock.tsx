"use client";

import { Copy, Download, FileCode2 } from "lucide-react";
import { useState } from "react";
import { tokenizePython, type Token } from "@/lib/highlight";
import { BUTTON } from "./ui";

const TONE: Record<Token["kind"], string> = {
  kw: "text-brand",
  str: "text-ok",
  num: "text-info",
  com: "text-fg-subtle italic",
  text: "",
};

// Inset outline: the pre sits inside a clipping scroll container.
const PRE_FOCUS = "focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-brand";

/** Highlighted Python in an editor frame (file tab, line gutter), with Copy and Download actions. */
export function CodeBlock({ code, onDownload }: { code: string; onDownload: () => void }) {
  const [status, setStatus] = useState("");
  const lines = code.replace(/\n$/, "").split("\n").length;

  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setStatus("Copied");
    } catch {
      setStatus("Copy failed");
    }
  }

  return (
    <div className="flex min-w-0 flex-col overflow-hidden rounded-lg border border-line-strong bg-sunken">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface pr-2">
        <span className="flex items-center gap-2 self-stretch border-r border-line border-t-2 border-t-brand bg-sunken px-3 py-2 font-mono text-xs text-fg">
          <FileCode2 aria-hidden="true" className="size-3.5 shrink-0 text-brand" />
          test_checkout_v1.py
          <span className="text-fg-subtle tabular-nums">· {lines} lines</span>
        </span>
        <div className="flex flex-wrap items-center gap-2 py-1.5">
          <span role="status" className="text-sm text-fg-muted">
            {status}
          </span>
          <button type="button" onClick={copy} className={BUTTON}>
            <Copy aria-hidden="true" className="size-4" />
            Copy
          </button>
          <button type="button" onClick={onDownload} className={BUTTON}>
            <Download aria-hidden="true" className="size-4" />
            Download
          </button>
        </div>
      </div>
      <div className="flex max-h-96 overflow-auto font-mono text-[13px] leading-6">
        <div
          aria-hidden="true"
          className="sticky left-0 shrink-0 select-none border-r border-line bg-sunken px-3 py-3 text-right text-fg-subtle tabular-nums"
        >
          {Array.from({ length: lines }, (_, i) => (
            <div key={i}>{i + 1}</div>
          ))}
        </div>
        <pre tabIndex={0} className={`flex-1 px-4 py-3 ${PRE_FOCUS}`}>
          <code>
            {tokenizePython(code).map((t, i) =>
              t.kind === "text" ? t.text : (
                <span key={i} className={TONE[t.kind]}>
                  {t.text}
                </span>
              ),
            )}
          </code>
        </pre>
      </div>
    </div>
  );
}
