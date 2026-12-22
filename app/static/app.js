const healthPill = document.getElementById("health-pill");
const searchForm = document.getElementById("search-form");
const searchError = document.getElementById("search-error");
const cacheBadge = document.getElementById("cache-badge");
const queryPreview = document.getElementById("query-preview");
const discoverCount = document.getElementById("discover-count");
const trackedCount = document.getElementById("tracked-count");
const discoverSummary = document.getElementById("discover-summary");
const trackedSummary = document.getElementById("tracked-summary");
const searchResults = document.getElementById("search-results");
const trackedList = document.getElementById("tracked-list");
const statusFilter = document.getElementById("status-filter");

function switchTab(tabName) {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

async function checkHealth() {
  try {
    const res = await fetch("/api/health");
    if (res.ok) {
      healthPill.textContent = "API Online";
      healthPill.classList.add("online");
    } else {
      healthPill.textContent = "API Error";
      healthPill.classList.add("offline");
    }
  } catch {
    healthPill.textContent = "API Offline";
    healthPill.classList.add("offline");
  }
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function repoFromUrl(repoUrl) {
  if (!repoUrl) return "unknown/repo";
  const parts = repoUrl.split("/repos/");
  return parts[1] || repoUrl;
}

function renderLabels(labels) {
  const names = (labels || [])
    .map((l) => (typeof l === "string" ? l : l?.name))
    .filter(Boolean)
    .slice(0, 4);
  return names
    .map((name) => {
      const cls = name.toLowerCase().includes("good first") ? "label-pill primary" : "label-pill";
      return `<span class="${cls}">${escapeHtml(name)}</span>`;
    })
    .join("");
}

async function saveIssue(item, btn) {
  const repoFullName = repoFromUrl(item.repository_url);
  const labels = (item.labels || []).map((l) => l.name).filter(Boolean);
  const body = {
    github_issue_id: item.id,
    repo_full_name: repoFullName,
    issue_number: item.number,
    title: item.title,
    html_url: item.html_url,
    language: document.getElementById("language").value.trim() || null,
    labels,
  };

  btn.disabled = true;
  const res = await fetch("/api/issues", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

  if (res.status === 409) {
    btn.textContent = "Tracked";
    return;
  }
  if (!res.ok) {
    btn.disabled = false;
    alert("Failed to track issue.");
    return;
  }
  btn.textContent = "Tracked";
  await loadTracked();
}

function renderSearchItems(items) {
  searchResults.innerHTML = "";
  discoverCount.textContent = String(items.length);

  if (!items.length) {
    searchResults.innerHTML = `<div class="empty-state">No open unassigned issues matched those filters.</div>`;
    return;
  }

  for (const item of items) {
    const repo = repoFromUrl(item.repository_url);
    const row = document.createElement("div");
    row.className = "issue-row";
    row.innerHTML = `
      <div class="issue-main">
        <div class="issue-repo">${escapeHtml(repo)} #${item.number}</div>
        <a class="issue-title" href="${escapeHtml(item.html_url)}" target="_blank" rel="noreferrer">${escapeHtml(item.title)}</a>
        <div class="issue-meta">${renderLabels(item.labels)}</div>
      </div>
      <div class="row-actions">
        <button type="button" class="btn-outline track-btn">Track</button>
      </div>
    `;
    const btn = row.querySelector(".track-btn");
    btn.addEventListener("click", () => saveIssue(item, btn));
    searchResults.appendChild(row);
  }
}

async function loadTracked() {
  const statusVal = statusFilter.value;
  const qs = statusVal ? `?status=${encodeURIComponent(statusVal)}` : "";
  const res = await fetch(`/api/issues${qs}`);
  if (!res.ok) return;

  const issues = await res.json();
  trackedCount.textContent = String(issues.length);
  trackedSummary.textContent = `${issues.length} tracked issue${issues.length === 1 ? "" : "s"}`;
  trackedList.innerHTML = "";

  if (!issues.length) {
    trackedList.innerHTML = `<div class="empty-state">No tracked issues yet. Switch to Discover to bookmark one.</div>`;
    return;
  }

  for (const issue of issues) {
    const row = document.createElement("div");
    row.className = "issue-row";
    row.innerHTML = `
      <div class="issue-main">
        <div class="issue-repo">${escapeHtml(issue.repo_full_name)} #${issue.issue_number}</div>
        <a class="issue-title" href="${escapeHtml(issue.html_url)}" target="_blank" rel="noreferrer">${escapeHtml(issue.title)}</a>
        <div class="issue-meta">${renderLabels(issue.labels)}</div>
        <div class="tracked-notes-row">
          <input type="text" class="notes-input" placeholder="Add contributor notes..." value="${escapeHtml(issue.notes || "")}" />
          <button type="button" class="btn-outline save-notes-btn">Save note</button>
        </div>
      </div>
      <div class="row-actions">
        <select class="status-select">
          ${["saved", "in_progress", "pr_submitted", "archived"]
            .map((s) => `<option value="${s}" ${issue.status === s ? "selected" : ""}>${s}</option>`)
            .join("")}
        </select>
        <button type="button" class="btn-danger-outline del-btn">Delete</button>
      </div>
    `;

    row.querySelector(".status-select").addEventListener("change", async (e) => {
      await fetch(`/api/issues/${issue.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: e.target.value }),
      });
      await loadTracked();
    });

    row.querySelector(".save-notes-btn").addEventListener("click", async (e) => {
      const notes = row.querySelector(".notes-input").value;
      const btn = e.currentTarget;
      const res = await fetch(`/api/issues/${issue.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ notes }),
      });
      if (res.ok) {
        btn.textContent = "Saved";
        setTimeout(() => { btn.textContent = "Save note"; }, 1200);
      }
    });

    row.querySelector(".del-btn").addEventListener("click", async () => {
      await fetch(`/api/issues/${issue.id}`, { method: "DELETE" });
      await loadTracked();
    });

    trackedList.appendChild(row);
  }
}

searchForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  searchError.classList.add("hidden");

  const params = new URLSearchParams();
  const lang = document.getElementById("language").value.trim();
  const label = document.getElementById("label").value.trim();
  const q = document.getElementById("query").value.trim();
  const refresh = document.getElementById("refresh").checked;

  if (lang) params.set("language", lang);
  if (label) params.set("label", label);
  if (q) params.set("q", q);
  if (refresh) params.set("refresh", "true");

  discoverSummary.textContent = "Searching GitHub issues…";
  const res = await fetch(`/api/search?${params.toString()}`);
  const data = await res.json();

  if (!res.ok) {
    discoverSummary.textContent = "Search failed";
    searchError.textContent = `Error ${res.status}: ${data.detail || "Unable to fetch issues."}`;
    searchError.classList.remove("hidden");
    return;
  }

  cacheBadge.textContent = `Cache: ${data.cache_hit ? "HIT" : "MISS"}`;
  cacheBadge.classList.remove("hidden");
  queryPreview.textContent = data.raw_query || "";
  discoverSummary.textContent = `Showing ${data.total_count} open unassigned issue${data.total_count === 1 ? "" : "s"}`;
  renderSearchItems(data.items || []);
});

statusFilter.addEventListener("change", loadTracked);

checkHealth();
loadTracked();
