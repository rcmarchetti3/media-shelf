import { RecommendedShelf } from "@/components/RecommendedShelf";
import { WatchPicker } from "@/components/WatchPicker";

export function RecommendationsPage() {
  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-bold tracking-tight sm:text-3xl">For You</h1>
        <p className="text-muted-foreground">
          Ask for something to watch tonight, or browse picks based on what you rate highly and finish.
        </p>
      </div>
      <WatchPicker />
      <RecommendedShelf
        fallback={
          <p className="text-sm text-muted-foreground">
            Recommendations are off: no AI provider is configured on the server.
          </p>
        }
      />
    </div>
  );
}
