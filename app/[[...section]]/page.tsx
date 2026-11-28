import { Suspense } from "react";
import { Console } from "@/components/console";

export default function Page(props: { params: Promise<{ section?: string[] }> }) {
  return (
    <Suspense fallback={<p className="px-4 py-6 text-sm">Loading section…</p>}>
      <Resolved params={props.params} />
    </Suspense>
  );
}

async function Resolved({ params }: { params: Promise<{ section?: string[] }> }) {
  const { section } = await params;
  return <Console section={section?.[0] ?? "deals"} />;
}
