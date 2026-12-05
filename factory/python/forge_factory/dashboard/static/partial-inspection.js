(() => {
  const panel = document.getElementById("partial-inspection");
  const settings = panel.closest("details");
  const form = panel.querySelector("form");
  const score = panel.querySelector("[data-score]");
  const findings = panel.querySelector("ul");
  const status = panel.querySelector("[data-status]");
  const approve = panel.querySelector("[data-approve]");
  const message = panel.querySelector("[data-message]");
  const threshold = form.elements.threshold;
  const enabled = form.elements.enabled;
  const automatic = form.elements.automatic;
  const manual = form.elements.manual_rework;
  const title = panel.querySelector("h2");
  let selectedOrder, selectedLine, url, report, dirty, pending, readPending, requestId = 0;

  const labels = {
    DISABLED: "Continue with gaps is off.",
    WAITING_FOR_EVIDENCE: "Waiting for the frozen SWE.1 inspection evidence.",
    PASS: "All scoped checks passed.",
    HOLD: "Held for repair or review.",
    WAITING_FOR_LOOP_LIMIT: "The threshold decision waits for the in-run inspection-and-fix limit.",
    PASS_WITH_OPEN_FINDINGS: "SWE.1 passed with documented open findings.",
    ELIGIBLE: "Eligible after bounded rework.",
    REVIEW_REQUIRED: "Human review required.",
    MANUAL_REWORK_REQUIRED: "Handoff held for human rework. Submit the revised work for independent inspection.",
  };
  function observed(data) {
    document.dispatchEvent(new CustomEvent("floor-inspection-observed", {
      detail: {order: selectedOrder, line: selectedLine, data},
    }));
  }

  function draw(data) {
    report = data;
    panel.hidden = !data.supported;
    if (settings) settings.hidden = panel.hidden;
    observed(data.supported === undefined && !data.status ? null : data);
    const processPolicy = Boolean(data.process_policy);
    const sealed = Boolean(data.continued || data.sealed);
    form.hidden = !data.supported || !data.settings || (sealed && !processPolicy);
    const phase = data.phase || "SWE.1";
    title.textContent = processPolicy ? `${phase} acceptance and handoff` : "SWE.1 inspection threshold";
    approve.hidden = !(data.review_window && data.status === "REVIEW_REQUIRED");
    const scoreOnly = data.mode === "SWE1_SCORE";
    const terminal = data.mode === "SWE1_TERMINAL";
    const optionLabel = enabled.closest("label");
    optionLabel.hidden = scoreOnly;
    optionLabel.lastChild.textContent = processPolicy || terminal ?
      ` Allow a ${phase} pass with documented open findings` : " Continue with gaps to SWE.2";
    automatic.closest("label").hidden = scoreOnly || processPolicy;
    threshold.closest("label").hidden = processPolicy;
    manual.closest("label").hidden = !processPolicy;
    manual.disabled = sealed;
    enabled.disabled = sealed;
    form.querySelector('button[type="submit"]').hidden = sealed;
    approve.textContent = terminal ? "Approve these SWE.1 findings" : "Approve these findings for SWE.2";
    const checked = data.evidence;
    score.textContent = checked ?
      `${checked.passed}/${checked.total} checks passed · ${data.percentage}% · threshold ${data.settings.threshold}%` : "";
    status.textContent = labels[data.status] || (data.continued ? "Continued with gaps to SWE.2." :
      "This order has no partial-inspection route.");
    if (processPolicy) {
      if (data.status === "WAITING_FOR_EVIDENCE") {
        status.textContent = `Waiting for the frozen ${phase} inspection evidence.`;
      } else if (data.status === "BLOCKED") {
        status.textContent = `${phase} is held for repair or evidence.`;
      } else if (data.status === "WAITING_FOR_LOOP_LIMIT") {
        status.textContent = "The factory continues rework while the existing rework rule allows it.";
      } else if (data.status === "DISABLED") {
        status.textContent = "Pass with open findings is off.";
      }
      if (data.status === "PASS_WITH_OPEN_FINDINGS") status.textContent = `${phase} passed with documented open findings.`;
      if (data.status === "INFRASTRUCTURE_INTERRUPTED") status.textContent = "The worker exited before acceptance. Recovery is required.";
      if (data.score_is_prior && checked) score.textContent = "Last completed inspection · " + score.textContent;
      if (checked?.native_verdict) score.textContent += ` · Inspection verdict ${checked.native_verdict}`;
      const scopes = Object.entries(data.scopes || {}).map(([key, counts]) => {
        const scope = key === "whole_architecture" ? "Whole architecture" : key.replaceAll("_", " ");
        return `${scope} ${counts.passed}/${counts.total} passed (${counts.judged} judged)`;
      });
      if (scopes.length) score.textContent += (score.textContent ? " · " : "") + scopes.join(" · ");
    }
    if (data.reason === "SCORE_MUST_EXCEED_THRESHOLD") {
      status.textContent = "The final score must exceed the threshold. Rework is required.";
    }
    if (scoreOnly) {
      status.textContent = "Inspection score. The threshold decision waits for the in-run inspection-and-fix limit.";
      if (checked?.scope_changed) {
        status.textContent = "The inspection inventory changed. Threshold comparison is paused.";
        score.textContent = `Threshold ${data.settings.threshold}% · score unavailable for comparison`;
      } else if (checked) {
        if (data.provisional) status.textContent += " Inspection in progress.";
        status.textContent += checked.native_verdict === "PENDING" ?
          " Current engineering verdict pending." : ` Engineering verdict ${checked.native_verdict}.`;
        score.textContent += ` · ${checked.judged}/${checked.total} judged`;
      }
    }
    if (data.review_window && checked) {
      const expires = new Date(data.review_window.expires_at);
      status.textContent += " Review closes " + expires.toISOString().slice(0, 16).replace("T", " ") + " UTC.";
    }
    const rows = (checked?.findings || []).map(finding => {
      const item = document.createElement("li");
      const proposal = data.impact?.findings?.[finding.finding_id];
      item.textContent = [finding.requirement_id, finding.criterion, finding.severity, finding.evidence,
        finding.required_action, proposal?.disposition?.replaceAll("_", " "), proposal?.rationale,
        typeof finding.downstream_impact === "string" ? finding.downstream_impact : null,
        finding.downstream_impact?.disposition === "INDEPENDENT_REVIEW_BEFORE_USE" ?
          "Independent review required before downstream use" : null, finding.owner,
        finding.revalidation?.join(" and ")].filter(Boolean).join(" · ");
      return item;
    });
    for (const hold of checked?.holds || []) {
      const item = document.createElement("li");
      item.textContent = hold.toLowerCase().replaceAll("_", " ");
      rows.push(item);
    }
    for (const assumption of data.upstream_assumptions || []) {
      const item = document.createElement("li");
      const requirements = assumption.upstream_finding?.downstream_impact?.requirements || [];
      item.textContent = ["SWE.1 assumption", requirements.join(", ") || assumption.id,
        assumption.assumption, assumption.downstream_impact, assumption.revalidation].filter(Boolean).join(" · ");
      rows.push(item);
    }
    findings.replaceChildren(...rows);
    if (!dirty && data.settings) {
      threshold.value = data.settings.threshold;
      enabled.checked = data.settings.enabled;
      automatic.checked = Boolean(data.settings.automatic);
      manual.checked = Boolean(data.settings.manual_rework);
      automatic.disabled = !enabled.checked;
    }
  }
  window.updatePartialInspection = async (order, line) => {
    const orderKey = order && (!line || line === "local") ? order : "";
    if (selectedOrder !== orderKey || selectedLine !== line) {
      selectedOrder = orderKey;
      selectedLine = line;
      url = "/partial-inspection.json?" + new URLSearchParams({line: "local", order});
      dirty = false;
      readPending = false;
      requestId++;
      message.textContent = "";
      draw({});
    }
    if (!orderKey || pending || readPending) return;
    const id = ++requestId;
    readPending = true;
    try {
      const response = await fetch(url, {cache: "no-store", signal: AbortSignal.timeout(10000)});
      if (id !== requestId) return;
      if (!response.ok) {
        observed(null);
        status.textContent = "Omniverse inspection settings are unavailable.";
        return;
      }
      const data = await response.json();
      if (id === requestId) draw(data);
    } catch {
      if (id === requestId) {
        observed(null);
        status.textContent = "Omniverse inspection settings are unavailable.";
      }
    } finally {
      if (id === requestId) readPending = false;
    }
  };
  async function send(body) {
    if (pending || !report?.supported) return;
    pending = true;
    requestId++;
    readPending = false;
    const order = selectedOrder;
    message.textContent = "Saving…";
    try {
      const response = await fetch(url, {
        method: "POST",
        headers: {"Content-Type": "application/json", "X-Forge-Control": "partial-inspection"},
        body: JSON.stringify(body),
      });
      const data = await response.json();
      if (order !== selectedOrder) return;
      if (!response.ok) {
        message.textContent = data.error || "The change could not be saved.";
        if (response.status === 409) dirty = false;
        return;
      }
      dirty = false;
      draw(data);
      message.textContent = body.action === "approve" ? "Review recorded." : "Settings saved.";
    } catch {
      if (order === selectedOrder) message.textContent = "Omniverse inspection settings are unavailable.";
    } finally {
      pending = false;
    }
  }
  form.addEventListener("input", () => {
    dirty = true;
    automatic.disabled = !enabled.checked;
    if (!enabled.checked) automatic.checked = false;
  });
  form.addEventListener("submit", event => {
    event.preventDefault();
    if (report?.sealed || !form.reportValidity()) return;
    if (report?.process_policy) {
      send({action: "configure", revision: report.settings.revision, manual_rework: manual.checked,
        enabled: enabled.checked});
      return;
    }
    send({action: "configure", revision: report?.settings.revision,
      threshold: threshold.valueAsNumber, enabled: enabled.checked,
      automatic: report?.mode === "SWE1_SCORE" ? false : automatic.checked});
  });
  approve.addEventListener("click", () => send({action: "approve", evidence_sha256: report?.evidence_sha256}));
})();
