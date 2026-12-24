import "@fontsource/barlow/latin-400.css";
import "@fontsource/barlow/latin-500.css";
import "@fontsource/barlow/latin-600.css";
import "@fontsource/barlow-condensed/latin-600.css";
import "@fontsource/jetbrains-mono/latin-400.css";
import "./index.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";
import { HashRouter, Route, Routes } from "react-router";

import { ComparePage } from "./ComparePage";
import { FlightDeck } from "./FlightDeck";
import { RootCausePage } from "./RootCausePage";
import { RunsPage } from "./RunsPage";
import { TestsPage } from "./TestsPage";
import { TourProvider } from "./Tour";
import { Notice } from "./ui";

// Requests go to a server on the same machine, so there is no need to wait and retry.
const queries = new QueryClient({
  defaultOptions: { queries: { retry: false, networkMode: "always" }, mutations: { networkMode: "always" } },
});

createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={queries}>
    <HashRouter>
      <TourProvider>
        <Routes>
          <Route path="/" element={<RunsPage />} />
          <Route path="/runs/:id" element={<FlightDeck />} />
          <Route path="/runs/:id/compare" element={<ComparePage />} />
          <Route path="/searches/:id" element={<RootCausePage />} />
          <Route path="/tests" element={<TestsPage />} />
          <Route path="*" element={<Notice title="There is no page here." />} />
        </Routes>
      </TourProvider>
    </HashRouter>
  </QueryClientProvider>,
);
