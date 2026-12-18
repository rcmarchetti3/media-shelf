import { Link, useLocation } from "react-router-dom";
import { cn } from "@/lib/utils";
import { icons } from "./nav-items";

/** The places you go most, one tap away on a phone. Everything else stays in the menu. */
const tabs = [
  { path: "/", label: "Home", icon: "Home" },
  { path: "/turntable", label: "Turntable", icon: "Turntable" },
  { path: "/search", label: "Search", icon: "Search" },
  { path: "/up-next", label: "Up Next", icon: "Bookmark" },
  { path: "/collection", label: "Collection", icon: "Library" },
];

export function TabBar() {
  const { pathname } = useLocation();

  return (
    <nav
      aria-label="Main"
      className="tab-bar sidebar-wood grid shrink-0 grid-cols-5 border-t border-sidebar-border md:hidden"
    >
      {tabs.map((tab) => {
        const active = tab.path === "/" ? pathname === "/" : pathname.startsWith(tab.path);
        return (
          <Link
            key={tab.path}
            to={tab.path}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex flex-col items-center gap-1 pb-2 pt-2.5 text-[11px] font-medium transition-colors",
              active ? "text-primary" : "text-sidebar-foreground/70 active:text-sidebar-foreground"
            )}
          >
            <svg
              className="h-6 w-6"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth={1.5}
              aria-hidden="true"
            >
              <path strokeLinecap="round" strokeLinejoin="round" d={icons[tab.icon]} />
            </svg>
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
