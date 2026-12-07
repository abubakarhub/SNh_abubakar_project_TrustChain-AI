// The page: loads the overview and the selected case, runs the actions, and shows one of five views.
// All state lives on the server; after every action the page reloads both from the API.
import { useCallback, useEffect, useRef, useState } from "react";
import { MotionConfig } from "motion/react";

import * as api from "./api";
import type { CaseDetail, Extractor, Message, Overview } from "./api";
import { NotRunYet, Problem, Skeleton } from "./components/bits";
import CaseHeader, { type Status } from "./components/CaseHeader";
import Rail from "./components/Rail";
import Tabs, { TABS, type TabId } from "./components/Tabs";
import AuditTab from "./tabs/AuditTab";
import ErrorsTab from "./tabs/ErrorsTab";
import FeedbackTab from "./tabs/FeedbackTab";
import GraphTab from "./tabs/GraphTab";
import VerdictTab from "./tabs/VerdictTab";

interface Route {
  caseId: string | null;
  tab: TabId;
}

/** The selected case and view live in the address, like #/case_0007/audit, so a link reopens the same screen. */
function readRoute(): Route {
  const [caseId, tab] = window.location.hash.replace(/^#\/?/, "").split("/");
  return { caseId: caseId || null, tab: TABS.find((item) => item.id === tab)?.id ?? "verdict" };
}

export default function App() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [detail, setDetail] = useState<CaseDetail | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [route, setRoute] = useState<Route>(readRoute);
  const [chosenExtractor, setChosenExtractor] = useState<Extractor | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [version, setVersion] = useState(0); // bumped after every action to reload from the server
  const statusId = useRef(0);

  useEffect(() => {
    const onHashChange = () => setRoute(readRoute());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  useEffect(() => {
    let stale = false;
    api
      .getOverview()
      .then((data) => {
        if (stale) return;
        setOverview(data);
        setLoadError(null);
      })
      .catch((error: Error) => {
        if (!stale) setLoadError(error.message);
      });
    return () => {
      stale = true;
    };
  }, [version]);

  const known = overview?.cases.find((item) => item.case_id === route.caseId);
  const summary = known ?? overview?.cases[0] ?? null;
  const caseId = summary?.case_id ?? null;

  useEffect(() => {
    if (!caseId) return;
    let stale = false;
    api
      .getCase(caseId)
      .then((data) => {
        if (!stale) setDetail(data);
      })
      .catch((error: Error) => {
        if (!stale) setLoadError(error.message);
      });
    return () => {
      stale = true;
    };
  }, [caseId, version]);

  const say = useCallback((text: string, tone: Status["tone"]) => {
    statusId.current += 1;
    setStatus({ id: statusId.current, text, tone });
  }, []);

  const act = useCallback(
    async (name: string, call: () => Promise<Message>) => {
      setBusy(name);
      try {
        say((await call()).message, "ok");
      } catch (error) {
        say(error instanceof Error ? error.message : "Something went wrong.", "error");
      } finally {
        setBusy(null);
        setVersion((current) => current + 1);
      }
    },
    [say],
  );

  if (!overview) {
    if (loadError) {
      return <Problem title="The app could not load" text={loadError} onRetry={() => setVersion((current) => current + 1)} />;
    }
    return (
      <div className="problem" aria-busy="true">
        <p>Loading TrustChain AI…</p>
      </div>
    );
  }
  if (!summary || !caseId) {
    return (
      <Problem
        title="No cases found"
        text="Generate the simulated cases on the server first: python -m trustchain.simulator --n 40 --seed 7"
        onRetry={() => setVersion((current) => current + 1)}
      />
    );
  }

  const extractor = chosenExtractor ?? overview.default_extractor;
  const current = detail?.case_id === caseId ? detail : null; // never show another case's data under this header
  const tab = route.tab;
  const go = (next: Partial<Route>) => {
    window.location.hash = `/${next.caseId ?? caseId}/${next.tab ?? tab}`;
  };

  let view;
  if (tab === "feedback") {
    view = <FeedbackTab overview={overview} />;
  } else if (tab === "errors") {
    view = <ErrorsTab errors={overview.errors} currentCase={caseId} />;
  } else if (!current) {
    view = <Skeleton height={320} />;
  } else if (!current.trace || !current.graph) {
    view = <NotRunYet />;
  } else if (tab === "verdict") {
    view = <VerdictTab key={current.trace.trace_id} trace={current.trace} policy={overview.policy} />;
  } else if (tab === "audit") {
    view = <AuditTab key={current.trace.trace_id} detail={current} trace={current.trace} policy={overview.policy} />;
  } else {
    view = <GraphTab key={current.trace.trace_id} graph={current.graph} decision={current.trace.decision} />;
  }

  return (
    <MotionConfig reducedMotion="user">
      <a className="skip-link" href="#main">
        Skip to main content
      </a>
      <div className="shell">
        <Rail
          overview={overview}
          caseId={caseId}
          busy={busy}
          onSelect={(id) => {
            setStatus(null);
            go({ caseId: id });
          }}
          onExperiment={() => act("experiment", () => api.runExperiment(extractor))}
          onReset={() => act("reset", api.resetState)}
        />
        <main id="main" className="main" tabIndex={-1}>
          <CaseHeader
            overview={overview}
            summary={summary}
            extractor={extractor}
            busy={busy}
            status={status}
            onExtractor={setChosenExtractor}
            onRun={() => act("run", () => api.runCase(caseId, extractor))}
            onRecord={(actual) => act("record", () => api.recordOutcome(caseId, actual, extractor))}
          />
          <Tabs active={tab} errorCount={overview.errors.length} onChange={(next) => go({ tab: next })} />
          <div key={tab} className="panel" role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
            {view}
          </div>
          <footer className="foot">{overview.notice}</footer>
        </main>
      </div>
    </MotionConfig>
  );
}
