import { BrowserRouter, Routes, Route, Navigate, Outlet } from "react-router-dom";
import { Toaster } from "@/components/ui/sonner";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { AuthProvider, useAuth } from "@/lib/auth";
import { AppLayout } from "@/components/layout/AppLayout";
import { LoginPage } from "@/pages/LoginPage";
import { RegisterPage } from "@/pages/RegisterPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { SearchPage } from "@/pages/SearchPage";
import { CollectionPage } from "@/pages/CollectionPage";
import { ItemDetailPage } from "@/pages/ItemDetailPage";
import { KidsPage } from "@/pages/KidsPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { TurntablePage } from "@/pages/TurntablePage";
import { RecommendationsPage } from "@/pages/RecommendationsPage";
import { YearReviewPage } from "@/pages/YearReviewPage";

function ProtectedRoute() {
  const { isAuthenticated, isLoading } = useAuth();

  if (isLoading) {
    return (
      <div className="flex h-screen items-center justify-center">
        <div className="text-center space-y-2">
          <div className="h-8 w-8 animate-spin rounded-full border-4 border-primary border-t-transparent mx-auto" />
          <p className="text-sm text-muted-foreground">Loading...</p>
        </div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace />;
  }

  return <Outlet />;
}

function PublicRoute() {
  const { isAuthenticated, isLoading } = useAuth();

  if (isLoading) return null;
  if (isAuthenticated) return <Navigate to="/" replace />;

  return <Outlet />;
}

function App() {
  return (
    <ErrorBoundary>
    <BrowserRouter>
      <AuthProvider>
        <Routes>
          <Route element={<PublicRoute />}>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/register" element={<RegisterPage />} />
          </Route>

          <Route element={<ProtectedRoute />}>
            <Route element={<AppLayout />}>
              <Route path="/" element={<DashboardPage />} />
              <Route path="/search" element={<SearchPage />} />
              <Route path="/collection" element={<CollectionPage key="collection" />} />
              <Route path="/up-next" element={<CollectionPage key="up-next" section="up-next" />} />
              <Route path="/kids" element={<KidsPage />} />
              <Route path="/turntable" element={<TurntablePage />} />
              <Route path="/recommendations" element={<RecommendationsPage />} />
              <Route path="/collection/:id" element={<ItemDetailPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="/year-review" element={<YearReviewPage />} />
            </Route>
          </Route>

          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        <Toaster />
      </AuthProvider>
    </BrowserRouter>
    </ErrorBoundary>
  );
}

export default App;
