export interface NavItem {
  path: string;
  label: string;
  icon: string;
}

export interface CollectionNavItem {
  type: string;
  label: string;
  icon: string;
}

export const topNavItems: NavItem[] = [
  { path: "/", label: "Home", icon: "Home" },
  { path: "/search", label: "Search", icon: "Search" },
  { path: "/up-next", label: "Up Next", icon: "Heart" },
  { path: "/turntable", label: "Turntable", icon: "Disc" },
  { path: "/recommendations", label: "For You", icon: "Sparkles" },
];

/** The main links, with the child's section after Up Next when there is one. */
export function withKids(items: NavItem[], kidsName: string | undefined): NavItem[] {
  if (!kidsName) return items;
  const at = items.findIndex((i) => i.path === "/up-next") + 1;
  return [...items.slice(0, at), { path: "/kids", label: kidsName, icon: "Balloon" }, ...items.slice(at)];
}

export const collectionNavItems: CollectionNavItem[] = [
  { type: "all", label: "All", icon: "Grid" },
  { type: "vinyl", label: "Vinyl", icon: "Disc" },
  { type: "movie", label: "Movies", icon: "Film" },
  { type: "show", label: "TV Shows", icon: "Tv" },
  { type: "book", label: "Books", icon: "Book" },
  { type: "audiobook", label: "Audiobooks", icon: "Headphones" },
  { type: "documentary", label: "Documentaries", icon: "Documentary" },
  { type: "game", label: "Games", icon: "Game" },
];

export const bottomNavItems: NavItem[] = [
  { path: "/settings", label: "Settings", icon: "Settings" },
];

export const icons: Record<string, string> = {
  Home: "M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6",
  Search: "M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z",
  Sparkles:
    "M9.813 15.904L9 18.75l-.813-2.846a4.5 4.5 0 00-3.09-3.09L2.25 12l2.846-.813a4.5 4.5 0 003.09-3.09L9 5.25l.813 2.846a4.5 4.5 0 003.09 3.09L15.75 12l-2.846.813a4.5 4.5 0 00-3.09 3.09zM18.259 8.715L18 9.75l-.259-1.035a3.375 3.375 0 00-2.455-2.456L14.25 6l1.036-.259a3.375 3.375 0 002.455-2.456L18 2.25l.259 1.035a3.375 3.375 0 002.456 2.456L21.75 6l-1.035.259a3.375 3.375 0 00-2.456 2.456z",
  // Books standing on a shelf, the last one leaning
  Library:
    "M4.5 4.5h3v15h-3z M7.5 7.5h4.5v12H7.5z M13.05 6.4l2.9-.78 3.62 13.5-2.9.78z M4.5 7.5h3 M7.5 10.5H12 M7.5 16.5H12",
  Settings:
    "M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.066 2.573c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.573 1.066c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.066-2.573c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z M15 12a3 3 0 11-6 0 3 3 0 016 0z",
  Disc:
    "M21 12a9 9 0 11-18 0 9 9 0 0118 0z M14.25 12a2.25 2.25 0 11-4.5 0 2.25 2.25 0 014.5 0z M12 6.375A5.625 5.625 0 006.375 12 M17.625 12A5.625 5.625 0 0112 17.625",
  Film: "M4.5 4.5h15A1.5 1.5 0 0121 6v12a1.5 1.5 0 01-1.5 1.5h-15A1.5 1.5 0 013 18V6a1.5 1.5 0 011.5-1.5z M7.5 4.5v15 M16.5 4.5v15 M3 12h18 M3 8.25h4.5 M3 15.75h4.5 M16.5 8.25H21 M16.5 15.75H21",
  Tv: "M6 20.25h12m-7.5-3v3m3-3v3m-10.125-3h17.25c.621 0 1.125-.504 1.125-1.125V4.875c0-.621-.504-1.125-1.125-1.125H3.375c-.621 0-1.125.504-1.125 1.125v11.25c0 .621.504 1.125 1.125 1.125z",
  Book: "M12 6.042A8.967 8.967 0 006 3.75c-1.052 0-2.062.18-3 .512v14.25A8.987 8.987 0 016 18c2.305 0 4.408.867 6 2.292m0-14.25a8.966 8.966 0 016-2.292c1.052 0 2.062.18 3 .512v14.25A8.987 8.987 0 0018 18a8.967 8.967 0 00-6 2.292m0-14.25v14.25",
  Headphones:
    "M3.75 15v-3a8.25 8.25 0 0116.5 0v3 M3.75 14.25h1.5a1.5 1.5 0 011.5 1.5v3a1.5 1.5 0 01-3 0v-4.5z M20.25 14.25h-1.5a1.5 1.5 0 00-1.5 1.5v3a1.5 1.5 0 003 0v-4.5z",
  // A video camera
  Documentary:
    "M15.75 10.5l4.72-4.72a.75.75 0 011.28.53v11.38a.75.75 0 01-1.28.53l-4.72-4.72M4.5 18.75h9a2.25 2.25 0 002.25-2.25v-9a2.25 2.25 0 00-2.25-2.25h-9A2.25 2.25 0 002.25 7.5v9a2.25 2.25 0 002.25 2.25z",
  Grid:
    "M3.75 6A2.25 2.25 0 016 3.75h2.25A2.25 2.25 0 0110.5 6v2.25a2.25 2.25 0 01-2.25 2.25H6a2.25 2.25 0 01-2.25-2.25V6zM3.75 15.75A2.25 2.25 0 016 13.5h2.25a2.25 2.25 0 012.25 2.25V18a2.25 2.25 0 01-2.25 2.25H6A2.25 2.25 0 013.75 18v-2.25zM13.5 6a2.25 2.25 0 012.25-2.25H18A2.25 2.25 0 0120.25 6v2.25A2.25 2.25 0 0118 10.5h-2.25a2.25 2.25 0 01-2.25-2.25V6zM13.5 15.75a2.25 2.25 0 012.25-2.25H18a2.25 2.25 0 012.25 2.25V18A2.25 2.25 0 0118 20.25h-2.25A2.25 2.25 0 0113.5 18v-2.25z",
  Heart:
    "M21 8.25c0-2.485-2.099-4.5-4.688-4.5-1.935 0-3.597 1.126-4.312 2.733-.715-1.607-2.377-2.733-4.313-2.733C5.1 3.75 3 5.765 3 8.25c0 7.22 9 12 9 12s9-4.78 9-12z",
  Balloon:
    "M12 3a6 6 0 016 6c0 3.6-3.2 7.5-6 7.5S6 12.6 6 9a6 6 0 016-6z M10.75 18.25L12 16.5l1.25 1.75z M12 18.25c0 1.5-1.5 1.25-1.5 2.75",
  Calendar:
    "M6.75 3v2.25M17.25 3v2.25M3 18.75V7.5a2.25 2.25 0 012.25-2.25h13.5A2.25 2.25 0 0121 7.5v11.25m-18 0A2.25 2.25 0 005.25 21h13.5A2.25 2.25 0 0021 18.75m-18 0v-7.5A2.25 2.25 0 015.25 9h13.5A2.25 2.25 0 0121 11.25v7.5",
  Game: "M6.75 8.25h10.5a4.5 4.5 0 014.5 4.5v.75a3.75 3.75 0 01-6.69 2.33l-.56-.7a1.5 1.5 0 00-1.17-.56h-2.66a1.5 1.5 0 00-1.17.56l-.56.7A3.75 3.75 0 012.25 13.5v-.75a4.5 4.5 0 014.5-4.5z M7.875 10.875v2.25 M6.75 12h2.25 M15.75 11.25h.008v.008h-.008z M17.25 12.75h.008v.008h-.008z",
};
