import type { Metadata } from "next";
import AuthGate from "@/components/AuthGate";
import MonitorForm from "@/components/MonitorForm";

export const metadata: Metadata = { title: "New monitor" };

export default function NewMonitorPage() {
  return (
    <AuthGate>
      <h1 className="mb-6 text-xl font-semibold tracking-tight">New monitor</h1>
      <MonitorForm />
    </AuthGate>
  );
}
