export function Button({
  children,
  variant = "primary",
  className = "",
  ...props
}) {
  return (
    <button className={`button button-${variant} ${className}`.trim()} {...props}>
      {children}
    </button>
  );
}

/* Heartbeat line shown inside the assistant's glowing orb avatar */
function OrbIcon() {
  return (
    <svg className="orb-icon" viewBox="0 0 24 24" aria-hidden="true">
      <path d="M2.5 12.5h4.6l2.2-5.8 3.6 11 2.4-5.2h6.2" />
    </svg>
  );
}

export function Header({ onReset, busy }) {
  return (
    <header className="chat-header">
      <div className="brand">
        <span className="brand-mark" aria-hidden="true">
          <OrbIcon />
        </span>
        <span>
          <strong>Clinic Assistant</strong>
          <small>
            <span className="status-dot" aria-hidden="true" />
            Online · Care made easier
          </small>
        </span>
      </div>
      <Button variant="quiet" onClick={onReset} disabled={busy}>Start over</Button>
    </header>
  );
}

function DoctorCard({ doctor, onSelect, active, busy }) {
  return (
    <article className="doctor-card">
      <div className="doctor-avatar" aria-hidden="true">
        {doctor.name
          .trim()
          .split(/\s+/)
          .slice(0, 2)
          .map((part) => part[0])
          .join("")
          .toUpperCase()}
      </div>
      <div className="doctor-details">
        <div className="doctor-heading">
          <h3>{doctor.name}</h3>
          {doctor.specialization && (
            <span className="specialty-badge">{doctor.specialization}</span>
          )}
        </div>
        {doctor.education && <p className="doctor-meta">{doctor.education}</p>}
        {doctor.availability && (
          <p className="doctor-meta doctor-availability">{doctor.availability}</p>
        )}
        {doctor.reason && <p className="doctor-reason">{doctor.reason}</p>}
      </div>
      <Button
        className="doctor-action"
        disabled={!active || busy}
        onClick={() => onSelect(doctor)}
      >
        Book with {doctor.name}
      </Button>
    </article>
  );
}

function AppointmentDetails({ details, confirmation = false }) {
  const rows = confirmation
    ? [
        ["Doctor", details.doctor_name],
        ["Date", details.date],
        ["Time", details.time],
        ["Patient", details.patient_name],
      ]
    : [
        ["Doctor", details.doctor],
        ["Date", details.date],
        ["Time", details.time],
        ["Patient", details.patientName],
        ["Mobile", details.mobile],
      ];

  return (
    <dl className="appointment-details">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function ChatMessage({
  message,
  active,
  selectedValues = [],
  busy,
  onOption,
  onDoctor,
  onConfirmMulti,
}) {
  const isBot = message.sender === "bot";
  const result = message.type === "recommendations" ? message.payload : null;
  const doctorList = message.type === "doctors"
    ? message.payload?.doctors || []
    : result?.doctors || [];
  const canInteract = active && !busy;

  return (
    <article className={`chat-message chat-message-${message.sender}`}>
      {isBot && (
        <span className="chat-avatar" aria-hidden="true">
          <OrbIcon />
        </span>
      )}
      <div className="chat-message-content">
        <div className={`chat-bubble ${message.type === "urgent" ? "chat-bubble-urgent" : ""}`}>
          {message.text && <p className="chat-message-text">{message.text}</p>}

          {message.payload?.flags?.length > 0 && (
            <p className="urgent-flags">
              <strong>You selected:</strong> {message.payload.flags.join("; ")}
            </p>
          )}

          {result?.symptoms?.length > 0 && (
            <p className="reported-symptoms">
              Reported symptoms: <strong>{result.symptoms.join(", ")}</strong>
            </p>
          )}

          {doctorList.length > 0 && (
            <div className="doctor-list">
              {doctorList.map((doctor) => (
                <DoctorCard
                  key={doctor.name}
                  doctor={doctor}
                  active={canInteract}
                  busy={busy}
                  onSelect={(selectedDoctor) => onDoctor(message, selectedDoctor)}
                />
              ))}
            </div>
          )}

          {result?.notes?.map((note) => (
            <p className="recommendation-note" key={note}>{note}</p>
          ))}

          {message.type === "summary" && message.payload && (
            <AppointmentDetails details={message.payload} />
          )}
          {message.type === "confirmation" && message.payload && (
            <AppointmentDetails details={message.payload} confirmation />
          )}

          {message.options?.length > 0 && (
            <div className="quick-replies" aria-label="Quick reply options">
              {message.options.map((option) => (
                <button
                  type="button"
                  className={`quick-reply ${
                    selectedValues.includes(option.value) ? "selected" : ""
                  }`}
                  key={option.value}
                  aria-pressed={selectedValues.includes(option.value)}
                  disabled={!canInteract}
                  onClick={() => onOption(message, option)}
                >
                  {option.label}
                </button>
              ))}
              {message.multiSelect && active && (
                <button
                  type="button"
                  className="quick-reply quick-reply-confirm"
                  disabled={!canInteract || selectedValues.length === 0}
                  onClick={() => onConfirmMulti(message)}
                >
                  Confirm selection
                </button>
              )}
            </div>
          )}
        </div>
      </div>
      {!isBot && <span className="user-avatar" aria-hidden="true">You</span>}
    </article>
  );
}

export function TypingIndicator() {
  return (
    <div className="typing-indicator" role="status" aria-label="Assistant is typing">
      <span className="chat-avatar" aria-hidden="true">
        <OrbIcon />
      </span>
      <span className="typing-dots" aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
    </div>
  );
}