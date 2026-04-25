import NewsTable from "./components/NewsTable";
import StatusBar from "./components/StatusBar";

export default function App() {
  return (
    <div className="min-h-screen bg-bg text-ink page-shell">
      <div className="page-bands" aria-hidden="true" />
      <div className="page-content max-w-6xl mx-auto px-4 py-8 flex flex-col gap-5">
        <header className="rounded-2xl border border-[#8d4a4a] bg-brandy px-6 py-5 flex flex-col gap-3 shadow-sm">
          <div className="w-full px-1 py-1">
            <div className="min-w-0 text-2xl sm:text-3xl font-semibold tracking-tight text-white text-center truncate">
              News Briefing Desk
            </div>
          </div>
          <div className="text-sm text-white/85 text-center">
            Less drama. More facts.
          </div>
        </header>

        <StatusBar />
        <NewsTable />

        <div />
      </div>
    </div>
  );
}
