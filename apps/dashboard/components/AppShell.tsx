import { ArrowRight, FlaskConical, Play } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { Logo } from "@/components/Logo";
import { MobileNav } from "@/components/MobileNav";
import { NavLinks } from "@/components/NavLinks";
import { CARD, FOCUS } from "@/components/ui";
import { api } from "@/lib/api";
import { guard } from "@/lib/guard";
import type { ProjectInfo } from "@/lib/types";
/** Project identity for the shell; null on any failure, since pages render their own errors. */
async function projectInfo(): Promise<ProjectInfo | null> {
  if (!(await guard()).ok) return null;
  const res = await api.overview();
  return res.ok ? res.data.project : null;
}
/** Project name with an initial badge and, for demo projects, the "Demo environment" chip. */
function ProjectCard({ project }: { project: ProjectInfo }) {
  return (
    <div className={`${CARD} flex min-w-0 items-start gap-3 p-3`}>
      <span
        aria-hidden="true"
        className="grid size-8 shrink-0 place-items-center rounded-md border border-brand/30 bg-brand-tint font-mono text-sm font-semibold uppercase text-brand"
      >
        {project.name.slice(0, 1)}
      </span>
      <div className="flex min-w-0 flex-col gap-1.5">
        <p className="font-mono text-[11px] uppercase tracking-[0.14em] text-fg-muted">Project</p>
        <p className="min-w-0 break-all text-sm font-medium text-fg">{project.name}</p>
        {project.is_demo ? (
          <span className="inline-flex w-fit items-center gap-1 rounded-md bg-warn-tint px-2 py-0.5 text-xs font-medium text-warn">
            <FlaskConical aria-hidden="true" className="size-3.5 shrink-0" />
            Demo environment
          </span>
        ) : null}
      </div>
    </div>
  );
}
export async function AppShell({ children }: { children: ReactNode }) {
  const project = await projectInfo();
  const card = project ? <ProjectCard project={project} /> : null;
  return (
    <div className="min-h-screen bg-shell lg:flex">
      <a
        href="#main"
        className={`sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-60 focus:rounded-md focus:bg-raised focus:px-3 focus:py-2 ${FOCUS}`}
      >
        Skip to main content
      </a>
      <MobileNav>{card}</MobileNav>
      {/* Only one <header> is visible at a time: this sidebar at lg+, the MobileNav top bar below.
          The column carries the surface so it spans the page; the header inside stays sticky. */}
      <div className="hidden border-r border-line bg-surface/60 lg:block lg:w-64 lg:shrink-0">
      <header className="hidden bg-sheen lg:sticky lg:top-0 lg:flex lg:h-screen lg:flex-col lg:gap-5 lg:overflow-y-auto lg:py-4">
        <Link href="/" className={`mx-4 flex min-h-11 items-center rounded-md ${FOCUS}`}>
          <Logo />
        </Link>
        {card ? <div className="px-4">{card}</div> : null}
        <NavLinks />
        <div className="mt-auto px-4">
          <Link
            href="/demo"
            className={`group relative flex flex-col gap-2 overflow-hidden ${CARD} p-3 transition-[border-color,transform] duration-200 before:absolute before:inset-x-0 before:top-0 before:h-px before:bg-linear-to-r before:from-transparent before:via-brand before:to-transparent hover:border-brand/60 active:translate-y-px ${FOCUS}`}
          >
            <span className="flex items-center gap-2 text-sm font-medium text-fg">
              <span aria-hidden="true" className="grid size-6 place-items-center rounded-md bg-brand-tint">
                <Play className="size-3.5 fill-brand text-brand" />
              </span>
              Break a checkout
            </span>
            <span className="text-xs leading-relaxed text-fg-muted">
              Run the synthetic checkout and watch the failure get recorded.
            </span>
            <span className="inline-flex items-center gap-1 font-mono text-xs font-medium text-brand">
              Open playground
              <ArrowRight
                aria-hidden="true"
                className="size-3.5 transition-transform duration-200 group-hover:translate-x-0.5"
              />
            </span>
          </Link>
        </div>
      </header>
      </div>
      <main id="main" tabIndex={-1} className="min-w-0 flex-1 px-4 py-6 md:px-6 lg:px-10 lg:py-8">
        <div className="mx-auto w-full max-w-[1360px]">{children}</div>
      </main>
    </div>
  );
}
