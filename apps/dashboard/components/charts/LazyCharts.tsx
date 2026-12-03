"use client";
// `ssr: false` is only allowed in Client Components (Next 16 lazy-loading guide), so the
// overview imports its charts from here; Recharts stays out of the server bundle.
import dynamic from "next/dynamic";
import { ChartSkeleton } from "@/components/Skeleton";

export const AreaTrend = dynamic(
  () => import("@/components/charts/Charts").then((m) => m.AreaTrend),
  { ssr: false, loading: ChartSkeleton },
);
export const LatencyLines = dynamic(
  () => import("@/components/charts/Charts").then((m) => m.LatencyLines),
  { ssr: false, loading: ChartSkeleton },
);
export const StatusBars = dynamic(
  () => import("@/components/charts/Charts").then((m) => m.StatusBars),
  { ssr: false, loading: ChartSkeleton },
);
export const VerdictDonut = dynamic(
  () => import("@/components/charts/Charts").then((m) => m.VerdictDonut),
  { ssr: false, loading: ChartSkeleton },
);
export const RateDonut = dynamic(
  () => import("@/components/charts/Charts").then((m) => m.RateDonut),
  { ssr: false, loading: ChartSkeleton },
);
