"use client";

import EmptyState from "@/components/EmptyState";
import PageHeader from "@/components/PageHeader";
import { Container } from "@/components/Section";
import { useRole } from "@/lib/role";

/** Nav item plus a route, and nothing else: no metric components, no fetching,
 *  no placeholder numbers standing in for measurements. */
export default function BenchmarksPage() {
  const { role } = useRole();

  return (
    <Container className="max-w-[64rem] pb-28 md:pb-16">
      <div id="content">
        <PageHeader eyebrow="measurement · admin" title="Benchmarks" />
      </div>
      <div className="pt-6">
        {role === "admin" ? (
          <EmptyState
            title="not wired yet"
            body="recall@10 and p95 latency will render here, alongside cost-per-query against a managed vector DB."
          />
        ) : (
          <EmptyState
            title="admin only"
            body="Switch the role at the bottom of the nav to admin to see this page."
          />
        )}
      </div>
    </Container>
  );
}
