// shortcut: typed only for the component tests; install @types/react-dom if more of react-dom is used.
declare module "react-dom/server" {
  import type { ReactNode } from "react";
  export function renderToStaticMarkup(node: ReactNode): string;
}
