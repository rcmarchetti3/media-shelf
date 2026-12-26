import { useEffect } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { useKidsShelf } from "@/hooks/useKidsShelf";

const ROUTE_TITLES: Record<string, string> = {
  "/": "Home",
  "/search": "Search",
  "/collection": "Shelf",
  "/up-next": "Up Next",
  "/recommendations": "For You",
  "/turntable": "Turntable",
  "/settings": "Settings",
  "/year-review": "Year in review",
  "/login": "Login",
  "/register": "Register",
};

const MEDIA_TYPE_LABELS: Record<string, string> = {
  vinyl: "Vinyl",
  book: "Books",
  movie: "Movies",
  show: "TV Shows",
  documentary: "Documentaries",
  audiobook: "Audiobooks",
  game: "Games",
};

/**
 * Sets the document title based on the current route.
 * Optionally accepts a custom suffix (e.g. item title for detail pages).
 */
export function usePageTitle(customTitle?: string) {
  const location = useLocation();
  const [searchParams] = useSearchParams();
  const kidsName = useKidsShelf()?.name;

  useEffect(() => {
    let title: string;

    if (customTitle) {
      title = customTitle;
    } else if (location.pathname.startsWith("/collection/") && location.pathname !== "/collection") {
      // Item detail page — will be set by the detail page with customTitle
      title = "Item Details";
    } else if (location.pathname === "/collection") {
      const type = searchParams.get("type");
      if (type && MEDIA_TYPE_LABELS[type]) {
        title = MEDIA_TYPE_LABELS[type];
      } else {
        title = "Shelf";
      }
    } else if (location.pathname === "/kids" && kidsName) {
      title = kidsName;
    } else {
      title = ROUTE_TITLES[location.pathname] || "MediaShelf";
    }

    document.title = title === "MediaShelf" ? "MediaShelf" : `${title} — MediaShelf`;
  }, [location.pathname, searchParams, customTitle, kidsName]);
}
