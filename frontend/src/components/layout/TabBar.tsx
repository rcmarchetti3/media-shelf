import { Link, useLocation } from "react-router-dom";
import { cn } from "@/lib/utils";
import { NavIcon } from "@/components/NavIcon";

/** The same five tabs as the iPhone app, in the same order. Everything else is in the menu or on Home. */
const tabs = [
  { path: "/", label: "Home", icon: "Home" },
  { path: "/collection", label: "Shelf", icon: "Library" },
  { path: "/recommendations", label: "For You", icon: "Sparkles" },
  { path: "/turntable", label: "Turntable", icon: "Disc" },
  { path: "/search", label: "Search", icon: "Search" },
];

export function TabBar() {
  const { pathname } = useLocation();

  return (
    <nav aria-label="Main" className="tab-bar glass-float md:hidden">
      {tabs.map((tab) => {
        // Up Next and the child's section are parts of the Shelf tab
        const active =
          tab.path === "/"
            ? pathname === "/"
            : pathname.startsWith(tab.path) || (tab.path === "/collection" && ["/up-next", "/kids"].includes(pathname));
        return (
          <Link
            key={tab.path}
            to={tab.path}
            aria-current={active ? "page" : undefined}
            className={cn("tab-bar-item", active && "text-primary")}
          >
            <NavIcon name={tab.icon} className="h-6 w-6" />
            {tab.label}
          </Link>
        );
      })}
    </nav>
  );
}
