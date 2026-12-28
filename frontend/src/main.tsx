import "@fontsource-variable/archivo/wdth.css";
import "./styles.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Incidents } from "./pages/Incidents";
import { Overview } from "./pages/Overview";
import { Settings } from "./pages/Settings";
import { TargetDetail } from "./pages/TargetDetail";
import { Targets } from "./pages/Targets";

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: true } },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<Overview />} />
            <Route path="awarie" element={<Incidents />} />
            <Route path="cele" element={<Targets />} />
            <Route path="cele/:id" element={<TargetDetail />} />
            <Route path="ustawienia" element={<Settings />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
