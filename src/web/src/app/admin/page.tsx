"use client";

import { useCallback, useEffect, useState } from "react";
import EmptyState from "@/components/EmptyState";
import OptimizerPanel from "@/components/OptimizerPanel";
import PageHeader from "@/components/PageHeader";
import ParametersPanel from "@/components/ParametersPanel";
import RetrievalSettings from "@/components/RetrievalSettings";
import Section, { Container } from "@/components/Section";
import StatRow from "@/components/StatRow";
import Upload from "@/components/Upload";
import { api } from "@/lib/api";
import { formatInt, formatUsd } from "@/lib/format";
import { useRole } from "@/lib/role";
import type { DocumentsResponse, ParametersResponse, Settings } from "@/lib/types";

export default function AdminPage() {
  const { role } = useRole();
  const [documents, setDocuments] = useState<DocumentsResponse | null>(null);
  const [parameters, setParameters] = useState<ParametersResponse | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (role !== "admin") return;
    try {
      const [nextDocuments, nextParameters, nextSettings] = await Promise.all([
        api.documents(role),
        api.parameters(role),
        api.settings(role),
      ]);
      setDocuments(nextDocuments);
      setParameters(nextParameters);
      setSettings(nextSettings);
      setError(null);
    } catch {
      setError("Could not reach the API. Is uvicorn running on :8000?");
    }
  }, [role]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Inline rather than a redirect, so switching role in a demo obviously
  // changes what the same URL shows.
  if (role !== "admin") {
    return (
      <Container className="max-w-[64rem] pb-28 md:pb-16">
        <PageHeader eyebrow="ingest · admin" title="Admin" />
        <div className="pt-6">
          <EmptyState
            title="admin only"
            body="This page ingests product data. Switch the role at the bottom of the nav to admin to see it."
          />
        </div>
      </Container>
    );
  }

  return (
    <Container className="max-w-[64rem] pb-28 md:pb-16">
      <div id="content">
        <PageHeader eyebrow="ingest · admin" title="Admin" />
      </div>

      <div className="pt-6">
        <StatRow
          stats={[
            { label: "documents", value: documents ? formatInt(documents.count) : "—" },
            {
              label: "lifetime spend",
              value: documents ? formatUsd(documents.total_cost_usd) : "—",
            },
            { label: "embedding model", value: documents?.embedding_model ?? "—" },
            { label: "dimensions", value: documents ? formatInt(documents.dims) : "—" },
          ]}
        />
      </div>

      {error && <p className="pt-4 text-sm text-muted-foreground">{error}</p>}

      <Section index="01" title="upload">
        <Upload onSettled={refresh} />
      </Section>

      <Section index="02" title="parameters the backend settled on">
        <ParametersPanel data={parameters} />
      </Section>

      <Section index="03" title="retrieval settings">
        <RetrievalSettings settings={settings} onChange={setSettings} />
      </Section>

      <Section index="04" title="knn parameter optimizer">
        <OptimizerPanel index={settings?.index ?? ""} />
      </Section>
    </Container>
  );
}
