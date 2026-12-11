/* Enterprise Expense Intelligence Frontend Controller */

const state = {
  view: "submit",
  personas: [],
  activePersonaIdx: 0,
  samples: [],
  selectedCategory: "Hotel",
  selectedFile: null,
  claims: [],
  pendingClaims: [],
  activeReviewId: null,
  ledgerStatusFilter: "",
  analytics: null,
};

const VIEW_TITLES = {
  submit: "Submit Expense Claim",
  review: "Finance Reviewer Workbench",
  ledger: "Claims & SOX Audit Ledger",
  insights: "Executive Insights & Policy Knowledge Base",
};

function esc(val) {
  if (val === null || val === undefined) return "";
  return String(val)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function money(val, currency = "USD") {
  const num = Number(val || 0);
  const sym = currency === "INR" ? "₹" : currency === "EUR" ? "€" : currency === "GBP" ? "£" : "$";
  return `${sym}${num.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function statusBadge(status) {
  const map = {
    AUTO_APPROVAL: ["badge-success", "Auto-Approved"],
    APPROVED_BY_REVIEWER: ["badge-success", "Approved (Full)"],
    APPROVED_WITH_DEDUCTIONS: ["badge-info", "Approved w/ Deductions"],
    PENDING_REVIEW: ["badge-warning", "Pending Review"],
    PENDING_CLARIFICATION: ["badge-warning", "Clarification Hold"],
    REJECTED_BY_REVIEWER: ["badge-danger", "Rejected"],
  };
  const [cls, label] = map[status] || ["badge-info", status];
  return `<span class="badge ${cls}">${esc(label)}</span>`;
}

function riskBadge(tier, score) {
  const cls =
    tier === "LOW" ? "badge-success" :
    tier === "MEDIUM" ? "badge-info" :
    tier === "HIGH" ? "badge-warning" : "badge-danger";
  return `<span class="badge ${cls}">${esc(tier)} · ${Number(score || 0)}</span>`;
}

function showToast(msg) {
  const el = document.getElementById("app-toast");
  el.textContent = msg;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 3600);
}

/* Navigation & Theme */
function switchView(viewName) {
  state.view = viewName;
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === viewName);
  });
  document.querySelectorAll(".view-pane").forEach((p) => {
    p.classList.toggle("active", p.id === `view-${viewName}`);
  });
  document.getElementById("topbar-heading").textContent = VIEW_TITLES[viewName] || "Workspace";

  if (viewName === "review") refreshReviewQueue();
  if (viewName === "ledger") refreshLedger();
  if (viewName === "insights") refreshInsights();
}

function initTheme() {
  const saved = localStorage.getItem("tc_theme") || "light";
  document.documentElement.setAttribute("data-theme", saved);
  const btn = document.getElementById("theme-toggle-btn");
  btn.textContent = saved === "dark" ? "Light Mode" : "Dark Mode";
  btn.addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("tc_theme", next);
    btn.textContent = next === "dark" ? "Light Mode" : "Dark Mode";
  });
}

/* Dynamic Category Inputs (Progressive Disclosure) */
function renderCategoryFields(cat) {
  const box = document.getElementById("dynamic-cat-fields");
  if (cat === "Hotel") {
    box.innerHTML = `
      <div class="form-row">
        <div>
          <label style="font-size:12.5px;font-weight:600;">Market Tier</label>
          <select id="f-market-tier" class="input">
            <option value="1">Tier 1 — High-Cost Global ($325/night)</option>
            <option value="2" selected>Tier 2 — Major Business ($250/night)</option>
            <option value="3">Tier 3 — Standard Regional ($195/night)</option>
          </select>
        </div>
        <div>
          <label style="font-size:12.5px;font-weight:600;">Consecutive Nights</label>
          <input type="number" id="f-nights" class="input" min="1" value="2" />
        </div>
      </div>
      <div style="margin-bottom:12px;">
        <label class="checkbox-line">
          <input type="checkbox" id="f-conf-block" />
          Official Conference Partner Block ($265/night Tier 2 w/ CORP-TECH-04)
        </label>
      </div>`;
  } else if (cat === "Meals") {
    box.innerHTML = `
      <div class="form-row">
        <div>
          <label style="font-size:12.5px;font-weight:600;">Meal Classification</label>
          <select id="f-meal-type" class="input">
            <option value="Individual Overnight">Individual Overnight ($125/day)</option>
            <option value="Client Entertainment">Client Entertainment ($100/guest)</option>
            <option value="Executive QBR">Executive QBR ($135/guest)</option>
            <option value="Internal Team">Internal Team ($30/$55)</option>
          </select>
        </div>
        <div>
          <label style="font-size:12.5px;font-weight:600;">Attendee Count</label>
          <input type="number" id="f-attendees" class="input" min="1" value="1" />
        </div>
      </div>
      <div class="form-group">
        <label>Attendee Names, Titles &amp; Companies (Required for Client Meals)</label>
        <input type="text" id="f-attendee-details" class="input" placeholder="e.g., Elena Rostova (TechCorp), Sarah Lin (Acme CTO)" />
      </div>`;
  } else if (cat === "Airfare / Travel") {
    box.innerHTML = `
      <div class="form-row">
        <div>
          <label style="font-size:12.5px;font-weight:600;">Route Type</label>
          <select id="f-flight-type" class="input">
            <option value="Domestic">Domestic (Economy Mandatory)</option>
            <option value="International">International</option>
          </select>
        </div>
        <div>
          <label style="font-size:12.5px;font-weight:600;">Cabin Class</label>
          <select id="f-cabin-class" class="input">
            <option value="Economy">Economy</option>
            <option value="Premium Economy">Premium Economy</option>
            <option value="Business">Business</option>
            <option value="First">First Class</option>
          </select>
        </div>
      </div>`;
  } else if (cat === "Ground Transport / Car Rental") {
    box.innerHTML = `
      <div class="form-row">
        <div>
          <label style="font-size:12.5px;font-weight:600;">Transport Mode</label>
          <select id="f-transport-mode" class="input">
            <option value="Ride-Hail / Transit">Ride-Hail / Public Transit</option>
            <option value="Car Rental">Car Rental ($60/day cap · TC-84920)</option>
            <option value="Personal Mileage">Personal Vehicle Mileage</option>
          </select>
        </div>
        <div>
          <label style="font-size:12.5px;font-weight:600;">Rental Days</label>
          <input type="number" id="f-rental-days" class="input" min="1" value="1" />
        </div>
      </div>`;
  } else if (cat === "SaaS / Cloud / IT") {
    box.innerHTML = `
      <div style="display:flex; gap:18px; margin-bottom:12px;">
        <label class="checkbox-line"><input type="checkbox" id="f-infosec" /> IT InfoSec Sign-Off</label>
        <label class="checkbox-line"><input type="checkbox" id="f-ergonomic" /> New-Hire Ergonomic Stipend (&le;$500)</label>
      </div>`;
  } else if (cat === "Client Gifts") {
    box.innerHTML = `
      <div class="form-row">
        <div>
          <label style="font-size:12.5px;font-weight:600;">Recipient Count ($100/recipient/yr cap)</label>
          <input type="number" id="f-attendees" class="input" min="1" value="1" />
        </div>
        <div style="display:flex;align-items:end;padding-bottom:8px;">
          <label class="checkbox-line"><input type="checkbox" id="f-govt" /> Government Official (FCPA Gate)</label>
        </div>
      </div>`;
  } else {
    box.innerHTML = "";
  }
}

/* Render Detailed Audit Report HTML (shared by Submit Result & Drawer) */
function buildClaimReportHTML(claim) {
  const elig = claim.eligibility || {};
  const inv = claim.invoice || {};
  const pol = claim.policy_assessment || {};
  const cur = claim.currency || "USD";
  const timings = claim.node_timings_ms || {};

  let tone = "info";
  let headline = `Status: ${claim.final_status}`;
  if (claim.final_status === "AUTO_APPROVAL") {
    tone = "success";
    headline = `Auto-Approved for ${money(claim.eligible_amount, cur)} — All financial, fraud & policy gates passed`;
  } else if (claim.final_status === "PENDING_REVIEW" || claim.final_status === "PENDING_CLARIFICATION") {
    tone = "warning";
    headline = `Routed to ${claim.required_approver} — Net Eligible ${money(claim.eligible_amount, cur)} (${money(elig.total_deductions, cur)} deducted)`;
  } else if (claim.final_status === "REJECTED_BY_REVIEWER") {
    tone = "danger";
    headline = `Claim Rejected by Reviewer (${claim.reviewer_name || "Finance"})`;
  } else if (claim.final_status === "APPROVED_WITH_DEDUCTIONS" || claim.final_status === "APPROVED_BY_REVIEWER") {
    tone = "success";
    headline = `Finalized by ${claim.reviewer_name || "Finance"} — Approved ${money(claim.approved_amount, cur)}`;
  }

  const lineItems = (inv.line_items || []).map((li) => `
    <tr>
      <td>${esc(li.description || "Item")}</td>
      <td><span class="badge badge-info">${esc(li.category || "general")}</span></td>
      <td class="num-right">${li.quantity ?? "—"}</td>
      <td class="num-right">${li.unit_price ? money(li.unit_price, cur) : "—"}</td>
      <td class="num-right"><strong>${money(li.amount, cur)}</strong></td>
    </tr>
  `).join("");

  const deductions = (elig.deduction_items || []).map((d) => `
    <tr>
      <td>${esc(d.reason)}</td>
      <td class="mono">${esc(d.clause_reference)}</td>
      <td class="num-right" style="color:var(--danger);font-weight:600;">-${money(d.amount, cur)}</td>
    </tr>
  `).join("");

  const policyFlags = (pol.policy_flags || []).map((pf) => `
    <tr>
      <td class="mono">§${esc(pf.clause)} (p.${esc(pf.page)})</td>
      <td>${esc(pf.rule)}</td>
      <td>${esc(pf.observed)}</td>
      <td>${statusBadge(pf.severity)}</td>
    </tr>
  `).join("");

  const dups = (claim.duplicate_matches || []).map((d) =>
    `<div class="verdict-banner danger" style="padding:10px 14px;margin-bottom:8px;"><strong>Duplicate Alert:</strong> ${esc(d)}</div>`
  ).join("");

  const nearMatches = ((claim.duplicate_report || {}).near_matches || []).map((nm) => `
    <tr>
      <td class="mono">${esc(nm.claim_id)}</td>
      <td>${esc(nm.employee_id)}</td>
      <td><span class="badge ${nm.score >= 0.85 ? "badge-danger" : "badge-info"}">${Math.round(nm.score * 100)}%</span></td>
      <td>${esc(nm.why)}</td>
    </tr>
  `).join("");

  const ruleChecks = (claim.validation_checks || []).map((chk) => {
    const bCls =
      chk.status === "pass" ? "badge-success" :
      chk.status === "fail" ? "badge-danger" :
      chk.status === "warn" ? "badge-warning" : "badge-info";
    return `
      <tr>
        <td class="mono">${esc(chk.rule)}</td>
        <td><span class="badge ${bCls}">${esc(String(chk.status).toUpperCase())}</span></td>
        <td>${esc(chk.detail)}</td>
      </tr>`;
  }).join("");

  const reportUrl = `/api/v1/claims/${encodeURIComponent(claim.claim_id)}/report`;

  const events = (claim.audit_events || []).map((ev) => `
    <div class="timeline-item">
      <div class="timeline-dot"></div>
      <div>
        <div style="font-weight:600;font-size:13px;">${esc(ev.event_type)} <span class="mono" style="color:var(--muted);font-weight:400;">(${esc(ev.previous_status || "START")} → ${esc(ev.new_status)})</span></div>
        <div style="font-size:12px;color:var(--muted);">${esc(ev.actor)} · ${esc(ev.created_at.slice(0, 19).replace("T", " "))} UTC</div>
      </div>
    </div>
  `).join("");

  return `
    <div class="card">
      <div class="verdict-banner ${tone}">
        <div>
          <div style="font-weight:700;font-size:15px;">${esc(headline)}</div>
          <div style="font-size:12.5px;opacity:0.85;margin-top:2px;">
            Claim <span class="mono">${esc(claim.claim_id)}</span> · ${esc(claim.employee_name)} (${esc(claim.employee_id)}) · ${esc(claim.expense_category)}
          </div>
        </div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          ${riskBadge(claim.risk_tier, claim.risk_score)}
          ${statusBadge(claim.final_status)}
          <a href="${reportUrl}" target="_blank" class="icon-btn">Audit PDF ↗</a>
          ${claim.final_status === "PENDING_REVIEW" ? `<button type="button" class="icon-btn" onclick="openInReviewer('${esc(claim.claim_id)}')">Adjudicate →</button>` : ""}
        </div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Gross Receipt Billed</div>
          <div class="metric-val">${money(claim.invoice_total, cur)}</div>
          <div class="kpi-foot">${esc(inv.vendor_name || "Vendor")} · <span class="mono">${esc(inv.invoice_number || "N/A")}</span></div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Policy Deductions</div>
          <div class="metric-val" style="color:${Number(elig.total_deductions || 0) > 0 ? "var(--danger)" : "var(--ink)"};">
            -${money(elig.total_deductions || 0, cur)}
          </div>
          <div class="kpi-foot">${(elig.deduction_items || []).length} rule adjustment(s)</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Net Eligible Reimbursement</div>
          <div class="metric-val" style="color:var(--success);">${money(claim.eligible_amount, cur)}</div>
          <div class="kpi-foot">Approved: ${claim.approved_amount !== null ? money(claim.approved_amount, cur) : "Awaiting Review"}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">OCR Confidence</div>
          <div class="metric-val">${Math.round(Number(claim.overall_confidence || 0) * 100)}%</div>
          <div class="kpi-foot">Card: ${esc(inv.payment_card_last4 ? "****" + inv.payment_card_last4 : "N/A")} · Code: ${esc(inv.corporate_rate_code || "None")}</div>
        </div>
      </div>

      ${dups}

      <div class="pipeline-bar">
        <div class="pipe-step done"><div class="pipe-step-title"><span>1. Vision OCR</span><span>✓</span></div><div class="pipe-step-sub">${timings.extract_invoice ? Math.round(timings.extract_invoice) + " ms" : "Verified"}</div></div>
        <div class="pipe-step done"><div class="pipe-step-title"><span>2. Validation</span><span>✓</span></div><div class="pipe-step-sub">${timings.financial_validation ? timings.financial_validation + " ms" : "Rules + GSTIN"}</div></div>
        <div class="pipe-step done"><div class="pipe-step-title"><span>3a‖3b Parallel</span><span>✓</span></div><div class="pipe-step-sub">Dup ‖ ${(pol.citations || []).length} RAG clauses</div></div>
        <div class="pipe-step done"><div class="pipe-step-title"><span>3c–4. Fan-In</span><span>✓</span></div><div class="pipe-step-sub">${esc(claim.routing_status)}</div></div>
        <div class="pipe-step done"><div class="pipe-step-title"><span>5–6. Report</span><span>✓</span></div><div class="pipe-step-sub">SqliteSaver + PDF</div></div>
      </div>

      ${ruleChecks ? `
        <h3 style="font-size:14.5px;margin:18px 0 8px;">Deterministic Validation Checklist</h3>
        <div class="table-wrap" style="margin-bottom:16px;">
          <table class="clean-table">
            <thead><tr><th>Rule</th><th>Status</th><th>Detail</th></tr></thead>
            <tbody>${ruleChecks}</tbody>
          </table>
        </div>` : ""}

      ${nearMatches ? `
        <h3 style="font-size:14.5px;margin:18px 0 8px;">Historical Duplicate &amp; Near-Match Similarity (±2% / ±3 Days)</h3>
        <div class="table-wrap" style="margin-bottom:16px;">
          <table class="clean-table">
            <thead><tr><th>Matched Claim</th><th>Employee</th><th>Similarity</th><th>Reason</th></tr></thead>
            <tbody>${nearMatches}</tbody>
          </table>
        </div>` : ""}

      ${lineItems ? `
        <h3 style="font-size:14.5px;margin:18px 0 8px;">Itemized Receipt Charges</h3>
        <div class="table-wrap" style="margin-bottom:16px;">
          <table class="clean-table">
            <thead><tr><th>Description</th><th>Category</th><th class="num-right">Qty</th><th class="num-right">Unit</th><th class="num-right">Amount</th></tr></thead>
            <tbody>${lineItems}</tbody>
          </table>
        </div>` : ""}

      ${deductions ? `
        <h3 style="font-size:14.5px;margin:18px 0 8px;">Applied Policy Deductions</h3>
        <div class="table-wrap" style="margin-bottom:16px;">
          <table class="clean-table">
            <thead><tr><th>Reason</th><th>Policy Clause</th><th class="num-right">Deduction</th></tr></thead>
            <tbody>${deductions}</tbody>
          </table>
        </div>` : ""}

      ${policyFlags ? `
        <h3 style="font-size:14.5px;margin:18px 0 8px;">RAG Policy Compliance Flags</h3>
        <div class="table-wrap" style="margin-bottom:16px;">
          <table class="clean-table">
            <thead><tr><th>Clause</th><th>Policy Rule</th><th>Observed</th><th>Severity</th></tr></thead>
            <tbody>${policyFlags}</tbody>
          </table>
        </div>` : ""}

      <h3 style="font-size:14.5px;margin:18px 0 8px;">AI Audit Memorandum</h3>
      <div class="memo-box">${esc(claim.audit_summary || "No memorandum generated.")}</div>

      ${events ? `
        <h3 style="font-size:14.5px;margin:18px 0 8px;">Immutable SOX Audit Trail</h3>
        <div class="timeline">${events}</div>` : ""}
    </div>
  `;
}

window.openInReviewer = function(claimId) {
  state.activeReviewId = claimId;
  document.getElementById("claim-drawer").classList.remove("open");
  switchView("review");
};

/* Pipeline Animation Helper */
function animatePipeline(running) {
  const wrap = document.getElementById("live-pipeline-progress");
  if (!running) {
    wrap.style.display = "none";
    return null;
  }
  wrap.style.display = "block";
  let step = 1;
  for (let i = 1; i <= 5; i++) {
    const el = document.getElementById(`pstep-${i}`);
    el.classList.remove("active", "done");
    if (i === 1) el.classList.add("active");
  }
  return setInterval(() => {
    if (step < 5) {
      document.getElementById(`pstep-${step}`).classList.replace("active", "done");
      step++;
      document.getElementById(`pstep-${step}`).classList.add("active");
    }
  }, 3800);
}

/* Load Personas, Samples & Health */
async function bootstrapApp() {
  try {
    const [healthRes, sampleRes] = await Promise.all([
      fetch("/api/v1/health"),
      fetch("/api/v1/samples"),
    ]);
    if (healthRes.ok) {
      const h = await healthRes.json();
      document.getElementById("policy-id-label").textContent = h.policy_baseline;
      document.getElementById("health-status-text").textContent =
        `RAG Ready (${h.policy_chunks_indexed} chunks)`;
    }
    if (sampleRes.ok) {
      const data = await sampleRes.json();
      state.personas = data.personas || [];
      state.samples = data.samples || [];
      renderPersonas();
      renderSamples();
    }
    await updatePendingBadge();
  } catch (err) {
    console.error("Bootstrap error:", err);
  }
}

function renderPersonas() {
  const sel = document.getElementById("persona-select");
  sel.innerHTML = state.personas.map((p, idx) =>
    `<option value="${idx}">${esc(p.employee_name)} (${esc(p.employee_id)})</option>`
  ).join("");
  const updateMeta = () => {
    const p = state.personas[state.activePersonaIdx] || {};
    document.getElementById("persona-meta").textContent = `${p.employee_title || ""} · ${p.department || ""}`;
    document.getElementById("active-submitter-label").textContent = `${p.employee_name} (${p.employee_id})`;
  };
  sel.addEventListener("change", () => {
    state.activePersonaIdx = Number(sel.value);
    updateMeta();
  });
  updateMeta();
}

function renderSamples() {
  const box = document.getElementById("samples-container");
  box.innerHTML = state.samples.map((s) => {
    const badgeCls =
      s.outcome_tone === "success" ? "badge-success" :
      s.outcome_tone === "danger" ? "badge-danger" : "badge-warning";
    return `
      <div class="sample-card">
        <div>
          <div class="sample-top">
            <span class="badge ${badgeCls}">${esc(s.expected_outcome)}</span>
            <span class="sample-amt">${esc(s.amount_label)}</span>
          </div>
          <div class="sample-title">${esc(s.title)}</div>
          <div class="sample-desc" style="margin-top:4px;">${esc(s.description)}</div>
        </div>
        <button type="button" class="sample-run-btn" data-sample-id="${esc(s.id)}">
          Run Sample Audit →
        </button>
      </div>
    `;
  }).join("");

  box.querySelectorAll(".sample-run-btn").forEach((btn) => {
    btn.addEventListener("click", () => runSampleScenario(btn.dataset.sampleId, btn));
  });
}

async function runSampleScenario(sampleId, btn) {
  const origText = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Auditing via Gemini...";
  const timer = animatePipeline(true);
  try {
    const res = await fetch(`/api/v1/claims/sample/${sampleId}`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Sample execution failed");
    document.getElementById("latest-result-container").innerHTML = buildClaimReportHTML(data);
    await updatePendingBadge();
    showToast(`Claim ${data.claim_id} processed (${data.final_status})`);
    document.getElementById("latest-result-container").scrollIntoView({ behavior: "smooth" });
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    clearInterval(timer);
    animatePipeline(false);
    btn.disabled = false;
    btn.textContent = origText;
  }
}

async function updatePendingBadge() {
  const res = await fetch("/api/v1/claims?limit=200");
  if (!res.ok) return;
  const data = await res.json();
  state.claims = data.items || [];
  state.pendingClaims = state.claims.filter(
    (c) => c.final_status === "PENDING_REVIEW" || c.final_status === "PENDING_CLARIFICATION"
  );
  document.getElementById("nav-pending-count").textContent = state.pendingClaims.length;
}

/* Custom Receipt Upload & Form Submit */
function initUploadAndForm() {
  const dropzone = document.getElementById("receipt-dropzone");
  const fileInput = document.getElementById("receipt-file-input");
  const banner = document.getElementById("selected-file-banner");
  const nameSpan = document.getElementById("selected-file-name");

  function setFile(file) {
    state.selectedFile = file;
    if (file) {
      nameSpan.textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
      banner.style.display = "flex";
    } else {
      fileInput.value = "";
      banner.style.display = "none";
    }
  }

  dropzone.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    if (fileInput.files.length) setFile(fileInput.files[0]);
  });
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    if (e.dataTransfer.files.length) setFile(e.dataTransfer.files[0]);
  });
  document.getElementById("clear-file-btn").addEventListener("click", () => setFile(null));

  // Category chips
  document.querySelectorAll("#category-chips .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll("#category-chips .chip").forEach((c) => c.classList.remove("active"));
      chip.classList.add("active");
      state.selectedCategory = chip.dataset.cat;
      renderCategoryFields(state.selectedCategory);
    });
  });
  renderCategoryFields("Hotel");

  // Submit form
  document.getElementById("claim-submit-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.selectedFile) {
      showToast("Please select or drop a receipt PDF/image first (or click a Sample card above).");
      return;
    }
    const persona = state.personas[state.activePersonaIdx] || {
      employee_id: "EMP-1042",
      employee_name: "Priya Sharma",
      department: "Engineering",
      employee_title: "Engineer",
    };

    const fd = new FormData();
    fd.append("file", state.selectedFile);
    fd.append("employee_id", persona.employee_id);
    fd.append("employee_name", persona.employee_name);
    fd.append("department", persona.department);
    fd.append("employee_title", persona.employee_title);
    fd.append("expense_category", state.selectedCategory);
    fd.append("business_purpose", document.getElementById("business-purpose-input").value.trim());

    const claimed = document.getElementById("claimed-amount-input").value.trim();
    if (claimed) fd.append("claimed_amount", claimed);
    const po = document.getElementById("po-number-input").value.trim();
    if (po) fd.append("purchase_order_number", po);
    fd.append("vp_preapproval", document.getElementById("vp-preapproval-input").checked);

    const val = (id) => document.getElementById(id)?.value;
    const chk = (id) => Boolean(document.getElementById(id)?.checked);

    if (val("f-market-tier")) fd.append("market_tier", val("f-market-tier"));
    if (val("f-nights")) fd.append("nights", val("f-nights"));
    if (document.getElementById("f-conf-block")) fd.append("conference_hotel_block", chk("f-conf-block"));
    if (val("f-meal-type")) fd.append("meal_type", val("f-meal-type"));
    if (val("f-attendees")) fd.append("attendee_count", val("f-attendees"));
    if (val("f-attendee-details")) fd.append("attendee_details", val("f-attendee-details"));
    if (val("f-flight-type")) fd.append("flight_type", val("f-flight-type"));
    if (val("f-cabin-class")) fd.append("cabin_class", val("f-cabin-class"));
    if (val("f-transport-mode")) fd.append("transport_mode", val("f-transport-mode"));
    if (val("f-rental-days")) fd.append("rental_days", val("f-rental-days"));
    if (document.getElementById("f-infosec")) fd.append("infosec_approved", chk("f-infosec"));
    if (document.getElementById("f-ergonomic")) fd.append("is_new_hire_ergonomic", chk("f-ergonomic"));
    if (document.getElementById("f-govt")) fd.append("government_official_recipient", chk("f-govt"));

    const submitBtn = document.getElementById("submit-claim-btn");
    submitBtn.disabled = true;
    submitBtn.textContent = "Running AI Extraction & Policy Audit...";
    const timer = animatePipeline(true);

    try {
      const res = await fetch("/api/v1/claims", { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Claim validation failed");
      document.getElementById("latest-result-container").innerHTML = buildClaimReportHTML(data);
      await updatePendingBadge();
      showToast(`Claim ${data.claim_id} processed (${data.final_status})`);
      document.getElementById("latest-result-container").scrollIntoView({ behavior: "smooth" });
    } catch (err) {
      showToast(`Error: ${err.message}`);
    } finally {
      clearInterval(timer);
      animatePipeline(false);
      submitBtn.disabled = false;
      submitBtn.textContent = "Validate & Submit Expense Claim";
    }
  });
}

/* VIEW 2: Finance Reviewer Workbench */
async function refreshReviewQueue() {
  await updatePendingBadge();
  const selBox = document.getElementById("review-queue-selector");
  const bodyBox = document.getElementById("review-workbench-body");

  const queue = [...state.pendingClaims].sort((a, b) => (b.risk_score || 0) - (a.risk_score || 0));
  if (!queue.length) {
    selBox.innerHTML = "";
    bodyBox.innerHTML = `
      <div class="card" style="text-align:center;padding:44px 20px;">
        <div style="font-size:17px;font-weight:600;">Inbox Zero — All Claims Adjudicated</div>
        <div style="color:var(--muted);margin-top:6px;">No expense claims are currently waiting for Finance or VP review.</div>
      </div>`;
    return;
  }

  if (!state.activeReviewId || !queue.some((c) => c.claim_id === state.activeReviewId)) {
    state.activeReviewId = queue[0].claim_id;
  }

  selBox.innerHTML = queue.map((c) => `
    <button type="button" class="chip ${c.claim_id === state.activeReviewId ? "active" : ""}" data-cid="${esc(c.claim_id)}">
      ${esc(c.claim_id)} · ${esc(c.employee_name)} · ${money(c.invoice_total, c.currency)} (${esc(c.risk_tier)})
    </button>
  `).join("");

  selBox.querySelectorAll(".chip").forEach((ch) => {
    ch.addEventListener("click", () => {
      state.activeReviewId = ch.dataset.cid;
      refreshReviewQueue();
    });
  });

  const detailRes = await fetch(`/api/v1/claims/${state.activeReviewId}`);
  const claim = await detailRes.json();
  const cur = claim.currency || "USD";
  const isImage = /\.(png|jpg|jpeg|webp)$/i.test(claim.file_name || "");
  const docUrl = `/api/v1/claims/${encodeURIComponent(claim.claim_id)}/document`;

  const reasons = ((claim.routing_result || {}).reason || []).map((r) =>
    `<li style="margin-bottom:4px;">${esc(r)}</li>`
  ).join("");

  bodyBox.innerHTML = `
    <div class="workbench-split">
      <!-- Left: Document & Findings -->
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:start;margin-bottom:14px;">
          <div>
            <h2 style="font-size:18px;">${esc(claim.vendor_name || "Vendor")} — <span class="mono">${esc(claim.claim_id)}</span></h2>
            <div style="color:var(--muted);font-size:12.5px;margin-top:2px;">
              ${esc(claim.employee_name)} (${esc(claim.employee_id)}) · ${esc(claim.department)} · Purpose: ${esc(claim.business_purpose)}
            </div>
          </div>
          <div style="display:flex;gap:6px;">
            ${riskBadge(claim.risk_tier, claim.risk_score)}
            <a href="${docUrl}" target="_blank" class="icon-btn">Open File ↗</a>
          </div>
        </div>

        <div class="verdict-banner warning" style="display:block;margin-bottom:16px;">
          <div style="font-weight:600;margin-bottom:4px;">Escalation Triggers (Approver: ${esc(claim.required_approver)})</div>
          <ul style="margin:0;padding-left:18px;font-size:12.5px;">${reasons}</ul>
        </div>

        <h3 style="font-size:13.5px;margin-bottom:8px;">Original Receipt Preview</h3>
        ${isImage
          ? `<img src="${docUrl}" alt="Receipt" style="max-width:100%;border-radius:8px;border:1px solid var(--border);" />`
          : `<iframe src="${docUrl}" class="doc-preview-frame" title="Receipt PDF"></iframe>`
        }

        <h3 style="font-size:13.5px;margin:18px 0 8px;">AI Audit Memorandum</h3>
        <div class="memo-box">${esc(claim.audit_summary)}</div>
      </div>

      <!-- Right: Sticky 1-Click Adjudication Card -->
      <div class="card" style="position:sticky;top:78px;">
        <h3 style="font-size:16px;margin-bottom:4px;">Adjudicate Claim</h3>
        <div style="font-size:12.5px;color:var(--muted);margin-bottom:14px;">
          Billed: <strong>${money(claim.invoice_total, cur)}</strong> · Net Eligible: <strong style="color:var(--success);">${money(claim.eligible_amount, cur)}</strong>
        </div>

        <div class="preset-decision-grid" id="decision-tiles">
          <button type="button" class="decision-tile selected" data-dec="APPROVED_ADJUSTED" data-amt="${esc(claim.eligible_amount)}"
            data-note="Approved net eligible amount after deducting non-reimbursable / over-cap items per POL-FIN-2026-04.">
            <div class="decision-tile-title">Approve Eligible</div>
            <div class="decision-tile-sub">${money(claim.eligible_amount, cur)}</div>
          </button>
          <button type="button" class="decision-tile" data-dec="APPROVED" data-amt="${esc(claim.invoice_total)}"
            data-note="Approved full billed amount under documented business exception.">
            <div class="decision-tile-title">Approve Full</div>
            <div class="decision-tile-sub">${money(claim.invoice_total, cur)}</div>
          </button>
          <button type="button" class="decision-tile" data-dec="PENDING_CLARIFICATION" data-amt="${esc(claim.eligible_amount)}"
            data-note="Placed on hold pending additional itemization or VP exception sign-off from employee.">
            <div class="decision-tile-title">Request Info</div>
            <div class="decision-tile-sub">Hold Claim</div>
          </button>
          <button type="button" class="decision-tile" data-dec="REJECTED" data-amt="0.00"
            data-note="Rejected claim due to policy non-compliance / duplicate submission.">
            <div class="decision-tile-title" style="color:var(--danger);">Reject Claim</div>
            <div class="decision-tile-sub">$0.00 Payout</div>
          </button>
        </div>

        <form id="adjudicate-form">
          <input type="hidden" id="rev-decision" value="APPROVED_ADJUSTED" />
          <div class="form-row">
            <div>
              <label style="font-size:12px;font-weight:600;">Reviewer ID</label>
              <input type="text" id="rev-id" class="input" value="FIN-CTRL-01" required />
            </div>
            <div>
              <label style="font-size:12px;font-weight:600;">Approved (${esc(cur)})</label>
              <input type="number" step="0.01" min="0" id="rev-amount" class="input" value="${esc(claim.eligible_amount)}" required />
            </div>
          </div>
          <div class="form-group">
            <label>Reviewer Name &amp; Role</label>
            <input type="text" id="rev-name" class="input" value="Ananya Desai (Senior Finance Controller)" required />
          </div>
          <div class="form-group">
            <label>SOX Audit Rationale</label>
            <textarea id="rev-comments" class="input" rows="3" required>Approved net eligible amount after deducting non-reimbursable / over-cap items per POL-FIN-2026-04.</textarea>
          </div>
          <button type="submit" class="btn-primary" id="rev-submit-btn">Confirm &amp; Finalize Decision</button>
        </form>
      </div>
    </div>
  `;

  bodyBox.querySelectorAll(".decision-tile").forEach((tile) => {
    tile.addEventListener("click", () => {
      bodyBox.querySelectorAll(".decision-tile").forEach((t) => t.classList.remove("selected"));
      tile.classList.add("selected");
      document.getElementById("rev-decision").value = tile.dataset.dec;
      document.getElementById("rev-amount").value = tile.dataset.amt;
      document.getElementById("rev-comments").value = tile.dataset.note;
    });
  });

  document.getElementById("adjudicate-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("rev-submit-btn");
    btn.disabled = true;
    btn.textContent = "Resuming LangGraph...";
    try {
      const payload = {
        reviewer_id: document.getElementById("rev-id").value.trim(),
        reviewer_name: document.getElementById("rev-name").value.trim(),
        decision: document.getElementById("rev-decision").value,
        approved_amount: document.getElementById("rev-amount").value,
        comments: document.getElementById("rev-comments").value.trim(),
      };
      const res = await fetch(`/api/v1/claims/${encodeURIComponent(claim.claim_id)}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const updated = await res.json();
      if (!res.ok) throw new Error(updated.detail || "Review failed");
      showToast(`Claim ${claim.claim_id} finalized as ${updated.final_status}`);
      state.activeReviewId = null;
      await refreshReviewQueue();
    } catch (err) {
      showToast(`Error: ${err.message}`);
      btn.disabled = false;
      btn.textContent = "Confirm & Finalize Decision";
    }
  });
}

/* VIEW 3: Claims Ledger & Audit Drawer */
async function refreshLedger() {
  const q = document.getElementById("ledger-search-input").value.trim();
  const params = new URLSearchParams({ limit: "250" });
  if (state.ledgerStatusFilter) params.set("status", state.ledgerStatusFilter);
  if (q) params.set("search", q);

  const res = await fetch(`/api/v1/claims?${params}`);
  const data = await res.json();
  state.claims = data.items || [];

  const tbody = document.getElementById("ledger-tbody");
  if (!state.claims.length) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align:center;color:var(--muted);padding:28px;">No matching expense claims found.</td></tr>`;
    return;
  }

  tbody.innerHTML = state.claims.map((c) => `
    <tr class="clickable-row" data-cid="${esc(c.claim_id)}">
      <td class="mono" style="font-weight:600;color:var(--brand-ink);">${esc(c.claim_id)}</td>
      <td>
        <div style="font-weight:500;">${esc(c.employee_name)}</div>
        <div style="font-size:11.5px;color:var(--muted);">${esc(c.employee_id)} · ${esc(c.department)}</div>
      </td>
      <td>${esc(c.expense_category)}</td>
      <td>
        <div style="font-weight:500;">${esc(c.vendor_name || "N/A")}</div>
        <div class="mono" style="font-size:11.5px;color:var(--muted);">${esc(c.invoice_number || "")} · ${esc(c.invoice_date || "")}</div>
      </td>
      <td class="num-right">${money(c.invoice_total, c.currency)}</td>
      <td class="num-right" style="font-weight:600;">${money(c.eligible_amount, c.currency)}</td>
      <td>${riskBadge(c.risk_tier, c.risk_score)}</td>
      <td>${statusBadge(c.final_status)}</td>
    </tr>
  `).join("");

  tbody.querySelectorAll(".clickable-row").forEach((row) => {
    row.addEventListener("click", () => openClaimDrawer(row.dataset.cid));
  });
}

async function openClaimDrawer(claimId) {
  const res = await fetch(`/api/v1/claims/${encodeURIComponent(claimId)}`);
  if (!res.ok) return;
  const claim = await res.json();
  document.getElementById("drawer-claim-title").textContent = `Audit Dossier — ${claim.claim_id}`;
  document.getElementById("drawer-claim-body").innerHTML = buildClaimReportHTML(claim);
  document.getElementById("claim-drawer").classList.add("open");
}

function initLedgerControls() {
  document.querySelectorAll("#ledger-status-chips .chip").forEach((ch) => {
    ch.addEventListener("click", () => {
      document.querySelectorAll("#ledger-status-chips .chip").forEach((c) => c.classList.remove("active"));
      ch.classList.add("active");
      state.ledgerStatusFilter = ch.dataset.status;
      refreshLedger();
    });
  });

  document.getElementById("ledger-search-input").addEventListener("input", () => refreshLedger());

  document.getElementById("close-drawer-btn").addEventListener("click", () => {
    document.getElementById("claim-drawer").classList.remove("open");
  });
  document.getElementById("claim-drawer").addEventListener("click", (e) => {
    if (e.target.id === "claim-drawer") e.currentTarget.classList.remove("open");
  });

  document.getElementById("export-json-btn").addEventListener("click", () => {
    const blob = new Blob([JSON.stringify(state.claims, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "techcorp_sox_audit_ledger.json";
    a.click();
  });

  document.getElementById("export-csv-btn").addEventListener("click", () => {
    const headers = ["claim_id", "created_at", "employee_id", "employee_name", "expense_category", "vendor_name", "invoice_number", "invoice_total", "eligible_amount", "approved_amount", "risk_tier", "final_status"];
    const rows = [headers.join(",")];
    for (const c of state.claims) {
      rows.push(headers.map((h) => `"${String(c[h] ?? "").replace(/"/g, '""')}"`).join(","));
    }
    const blob = new Blob([rows.join("\n")], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "techcorp_expense_claims.csv";
    a.click();
  });
}

/* VIEW 4: Executive Insights & Policy RAG */
async function refreshInsights() {
  const res = await fetch("/api/v1/analytics/summary");
  if (!res.ok) return;
  const a = await res.json();

  document.getElementById("analytics-kpis").innerHTML = `
    <div class="kpi-card"><div class="kpi-label">Total Claims Audited</div><div class="metric-val">${a.total_claims}</div><div class="kpi-foot">Avg confidence: ${Math.round((a.average_confidence || 0) * 100)}%</div></div>
    <div class="kpi-card"><div class="kpi-label">Touchless Auto-Approval</div><div class="metric-val">${a.auto_approval_rate}%</div><div class="kpi-foot">${a.auto_approval_count} touchless · ${a.pending_review_count} in queue</div></div>
    <div class="kpi-card"><div class="kpi-label">Gross Claimed Spend</div><div class="metric-val">${money(a.total_claimed_amount)}</div><div class="kpi-foot">Across all categories</div></div>
    <div class="kpi-card"><div class="kpi-label">Net Approved Spend</div><div class="metric-val">${money(a.total_approved_amount)}</div><div class="kpi-foot">Eligible: ${money(a.total_eligible_amount)}</div></div>
    <div class="kpi-card"><div class="kpi-label">Policy Cost Avoidance</div><div class="metric-val" style="color:var(--success);">${money(a.policy_savings_amount)}</div><div class="kpi-foot">Automated cap &amp; item deductions</div></div>
  `;

  const cats = Object.entries(a.by_category || {});
  document.getElementById("category-breakdown-box").innerHTML = cats.length
    ? `<table class="clean-table"><thead><tr><th>Category</th><th class="num-right">Claims</th><th class="num-right">Claimed</th><th class="num-right">Eligible</th></tr></thead><tbody>` +
      cats.map(([cat, v]) => `<tr><td style="font-weight:500;">${esc(cat)}</td><td class="num-right">${v.count}</td><td class="num-right">${money(v.claimed_amount)}</td><td class="num-right">${money(v.eligible_amount)}</td></tr>`).join("") +
      `</tbody></table>`
    : `<div style="color:var(--muted);">No claims recorded yet.</div>`;

  const risks = Object.entries(a.by_risk_tier || {});
  document.getElementById("risk-breakdown-box").innerHTML = risks.map(([tier, cnt]) => {
    const pct = a.total_claims ? Math.round((cnt / a.total_claims) * 100) : 0;
    return `
      <div style="margin-bottom:12px;">
        <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:4px;">
          <span>${riskBadge(tier, pct + "%")}</span>
          <span style="font-weight:600;">${cnt} claim(s)</span>
        </div>
        <div style="height:7px;background:var(--surface-2);border-radius:999px;overflow:hidden;">
          <div style="height:100%;width:${pct}%;background:var(--brand);"></div>
        </div>
      </div>`;
  }).join("");

  const fbRes = await fetch("/api/v1/feedback?limit=8");
  if (fbRes.ok) {
    const fbData = await fbRes.json();
    const items = fbData.items || [];
    document.getElementById("feedback-memory-box").innerHTML = items.length
      ? `<table class="clean-table"><thead><tr><th>Claim</th><th>Decision</th><th class="num-right">Delta</th><th>Rationale</th></tr></thead><tbody>` +
        items.map((f) => `<tr><td class="mono">${esc(f.claim_id)}</td><td>${esc(f.reviewer_decision)}</td><td class="num-right">${money(f.amount_delta)}</td><td>${esc(f.reviewer_comments)}</td></tr>`).join("") +
        `</tbody></table>`
      : `<div style="color:var(--muted);font-size:12.5px;">Adjudicate a claim in Reviewer Queue to populate few-shot calibration memory.</div>`;
  }
}

async function runGstinLookup() {
  const g = document.getElementById("gstin-lookup-input").value.trim();
  if (!g) return;
  const res = await fetch(`/api/v1/gstin/${encodeURIComponent(g)}`);
  const d = await res.json();
  const cls = d.status === "Active" ? "badge-success" : (d.in_registry ? "badge-danger" : "badge-warning");
  document.getElementById("gstin-lookup-result").innerHTML = `
    <div style="border:1px solid var(--border);border-radius:8px;padding:10px 12px;background:var(--surface-2);font-size:12.5px;">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong class="mono">${esc(d.gstin)}</strong>
        <span class="badge ${cls}">${esc(d.status)}</span>
      </div>
      <div style="margin-top:4px;color:var(--ink-2);">
        Entity: <strong>${esc(d.legal_name || "Unlisted")}</strong> · State: ${esc(d.state_name || d.state_code || "N/A")} · Checksum: ${d.checksum_valid ? "Valid" : "Mismatch"}
      </div>
    </div>`;
}

async function runPolicySearch() {
  const q = document.getElementById("policy-search-input").value.trim();
  if (!q) return;
  const box = document.getElementById("policy-search-results");
  box.innerHTML = `<div style="color:var(--muted);">Searching ChromaDB vectors...</div>`;
  const res = await fetch(`/api/v1/policies/search?q=${encodeURIComponent(q)}&k=4`);
  const data = await res.json();
  box.innerHTML = (data.results || []).map((r, i) => `
    <div style="border:1px solid var(--border);border-radius:9px;padding:13px 15px;margin-bottom:10px;background:var(--surface-2);">
      <div style="display:flex;justify-content:space-between;margin-bottom:6px;">
        <span class="badge badge-info mono">Clause §${esc(r.clause)} · Page ${esc(r.page)}</span>
        <span style="font-size:11.5px;color:var(--muted);">Match #${i + 1} · ${esc(r.source)}</span>
      </div>
      <div style="font-size:12.5px;white-space:pre-wrap;color:var(--ink-2);">${esc(r.content)}</div>
    </div>
  `).join("");
}

document.addEventListener("DOMContentLoaded", () => {
  initTheme();
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
  initUploadAndForm();
  initLedgerControls();
  document.getElementById("policy-search-btn").addEventListener("click", runPolicySearch);
  document.getElementById("gstin-lookup-btn").addEventListener("click", runGstinLookup);
  document.getElementById("reindex-policy-btn").addEventListener("click", async () => {
    showToast("Re-indexing policy PDFs...");
    const res = await fetch("/api/v1/policies/ingest", { method: "POST" });
    const d = await res.json();
    showToast(`Indexed ${d.chunks_indexed} policy chunks into ChromaDB.`);
  });
  bootstrapApp();
});
