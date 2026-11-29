import type { RetrievalStatus } from "../../types/models";
import { StateBanner } from "./StateBanner";

export function RetrievalNotice({ status }: { status?: RetrievalStatus | null }) {
  if (!status?.message) return null;
  return <StateBanner tone="info">{status.message}</StateBanner>;
}
