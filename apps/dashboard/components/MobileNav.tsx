"use client";
import { Menu, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { Logo } from "@/components/Logo";
import { NavLinks } from "@/components/NavLinks";
import { FOCUS } from "@/components/ui";
const ICON_BUTTON = `inline-flex size-11 items-center justify-center rounded-md text-fg transition-[color,background-color,transform] duration-150 hover:bg-raised active:translate-y-px active:bg-sunken ${FOCUS}`;
const FOCUSABLE = 'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])';
/**
 * Below `lg`: a top bar with a menu button that opens the navigation as a modal drawer.
 * The drawer traps Tab, closes on Escape, backdrop click, any link click or a route change,
 * and returns focus to the menu button. `children` is the server-rendered project block.
 */
export function MobileNav({ children }: { children?: ReactNode }) {
  const path = usePathname();
  // Open only for the path it was opened on, so any navigation closes it without an effect.
  const [openOn, setOpenOn] = useState<string | null>(null);
  const open = openOn === path;
  const menuRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const wasOpen = useRef(false);
  useEffect(() => {
    if (open) {
      wasOpen.current = true;
      dialogRef.current?.querySelector<HTMLElement>(FOCUSABLE)?.focus();
      document.body.classList.add("overflow-hidden");
      return () => document.body.classList.remove("overflow-hidden");
    }
    if (wasOpen.current) {
      wasOpen.current = false;
      menuRef.current?.focus();
    }
  }, [open]);
  const close = () => setOpenOn(null);
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      close();
      return;
    }
    if (e.key !== "Tab" || !dialogRef.current) return;
    const els = [...dialogRef.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
    if (els.length === 0) return;
    const [first, last] = [els[0], els[els.length - 1]];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };
  return (
    <>
      <header className="sticky top-0 z-30 flex items-center justify-between gap-3 border-b border-line bg-surface/90 px-4 py-2 backdrop-blur-md lg:hidden">
        <Link href="/" className={`flex min-h-11 min-w-0 items-center rounded-md ${FOCUS}`}>
          <Logo />
        </Link>
        <button
          ref={menuRef}
          type="button"
          aria-label="Open navigation"
          aria-haspopup="dialog"
          aria-expanded={open}
          onClick={() => setOpenOn(path)}
          className={`${ICON_BUTTON} shrink-0 border border-line-strong bg-raised`}
        >
          <Menu aria-hidden="true" className="size-5" />
        </button>
      </header>
      {open ? (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div aria-hidden="true" onClick={close} className="absolute inset-0 bg-sunken/75 animate-fade-in" />
          <div
            ref={dialogRef}
            role="dialog"
            aria-modal="true"
            aria-label="Navigation"
            onKeyDown={onKeyDown}
            className="absolute inset-y-0 left-0 flex w-72 max-w-[85vw] flex-col gap-4 overflow-y-auto border-r border-line-strong bg-overlay py-3 shadow-drawer animate-slide-in"
          >
            <div className="flex items-center justify-between gap-2 px-4">
              <Link href="/" onClick={close} className={`flex min-h-11 min-w-0 items-center rounded-md ${FOCUS}`}>
                <Logo />
              </Link>
              <button type="button" aria-label="Close navigation" onClick={close} className={`${ICON_BUTTON} shrink-0`}>
                <X aria-hidden="true" className="size-5" />
              </button>
            </div>
            {children ? <div className="px-4">{children}</div> : null}
            <NavLinks onNavigate={close} />
          </div>
        </div>
      ) : null}
    </>
  );
}
