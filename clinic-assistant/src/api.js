async function request(path, options = {}) {
  const response = await fetch(`/api${path}`, {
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
