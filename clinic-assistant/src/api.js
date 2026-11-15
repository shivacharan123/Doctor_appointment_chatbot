const configuredApiBaseUrl = import.meta.env.VITE_API_BASE_URL?.trim() ?? "";
const API_BASE_URL = configuredApiBaseUrl.replace(/\/+$/, "");

async function request(path, options = {}) {
  if (import.meta.env.PROD && !API_BASE_URL) {
    throw new Error("Set VITE_API_BASE_URL to your deployed backend URL in Vercel.");
  }

  const response = await fetch(`${API_BASE_URL}/api${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json();
  if (!response.ok) {
    const detail = data.detail;
    throw new Error(typeof detail === "string" ? detail : "Request failed.");
  }
  return data;
}

export function getDoctors() {
  return request("/doctors");
}

export function getSlots(doctorName) {
  return request(`/doctors/${encodeURIComponent(doctorName)}/slots`);
}

export function getTriageStep(answers) {
  return request("/triage/step", {
    method: "POST",
    body: JSON.stringify({ answers }),
  });
}

export function submitTriageAnswer(answers, stepId, picked) {
  return request("/triage/answer", {
    method: "POST",
    body: JSON.stringify({ answers, step_id: stepId, picked }),
  });
}

export function bookAppointment(appointment) {
  return request("/appointments", {
    method: "POST",
    body: JSON.stringify(appointment),
  });
}
