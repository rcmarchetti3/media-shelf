import { Outlet } from "react-router-dom";
import { Sidebar } from "./Sidebar";
import { Header } from "./Header";
import { TabBar } from "./TabBar";
import { usePageTitle } from "@/hooks/usePageTitle";

export function AppLayout() {
  usePageTitle();

  // The bars float over <main>, so content scrolls behind their glass.
  // dvh, not vh: on phones 100vh runs under the browser toolbar and would hide the tab bar
  return (
    <div className="flex h-dvh overflow-hidden">
      <Sidebar />
      <div className="relative flex flex-1 flex-col overflow-hidden">
        <Header />
        <main className="app-main flex-1 overflow-y-auto p-4 md:p-6">
          <Outlet />
        </main>
        <TabBar />
      </div>
    </div>
  );
}
