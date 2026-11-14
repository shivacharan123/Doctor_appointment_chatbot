import { useEffect, useRef, useState } from "react";
import {
  bookAppointment,
  getDoctors,
  getSlots,
  getTriageStep,
  submitTriageAnswer,
} from "./api";
import { Button, ChatMessage, Header, TypingIndicator } from "./components/UI";

const WELCOME_MESSAGE = {
  id: "welcome",
  sender: "bot",
  type: "text",
  text: "Hello! I’m your clinic assistant. I can help you find the right doctor or book with a doctor you already have in mind. How would you like to begin?",
  options: [
    { label: "Help me choose a doctor", value: "triage" },
    { label: "I know my doctor", value: "doctors" },
  ],
};

const displayDoctorName = (name = "") =>
  /^Dr\.?\s/i.test(name) ? name : `Dr. ${name}`;

const formatDate = (date) => {
  const parsed = new Date(`${date}T00:00:00`);
  if (Number.isNaN(parsed.getTime())) return date;
  return new Intl.DateTimeFormat(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(parsed);
};

function App() {
  const [messages, setMessages] = useState([WELCOME_MESSAGE]);
  const [activeMessageId, setActiveMessageId] = useState(WELCOME_MESSAGE.id);
  const [phase, setPhase] = useState("welcome");
  const [answers, setAnswers] = useState({});
  const [step, setStep] = useState(null);
  const [picked, setPicked] = useState([]);
  const [doctors, setDoctors] = useState([]);
  const [slots, setSlots] = useState({});
  const [doctor, setDoctor] = useState(null);
  const [date, setDate] = useState("");
  const [time, setTime] = useState("");
  const [patientName, setPatientName] = useState("");
  const [mobile, setMobile] = useState("");
  const [inputValue, setInputValue] = useState("");
  const [inputError, setInputError] = useState("");
  const [busy, setBusy] = useState(false);
  const messageSequence = useRef(0);
  const chatEndRef = useRef(null);
  const inputRef = useRef(null);

  const createMessage = (message) => ({
    ...message,
    id: `message-${++messageSequence.current}`,
  });

  const appendMessage = (message) => {
    const nextMessage = createMessage(message);
    setMessages((current) => [...current, nextMessage]);
    return nextMessage.id;
  };

  const appendBotMessage = (message, actionable = false) => {
    const id = appendMessage({ sender: "bot", type: "text", ...message });
    setActiveMessageId(actionable ? id : null);
    return id;
  };

  const completeMessage = (messageId, answer) => {
    setMessages((current) =>
      current.map((message) =>
        message.id === messageId ? { ...message, answered: answer } : message,
      ),
    );
    setActiveMessageId(null);
  };

  const recordUserMessage = (text, replyTo) => {
    appendMessage({ sender: "user", type: "text", text, replyTo });
  };

  const recordChoice = (message, text, answer) => {
    completeMessage(message.id, answer);
    recordUserMessage(text, message.id);
  };

  const resetConversation = () => {
    messageSequence.current = 0;
    setMessages([WELCOME_MESSAGE]);
    setActiveMessageId(WELCOME_MESSAGE.id);
    setPhase("welcome");
    setAnswers({});
    setStep(null);
    setPicked([]);
    setDoctors([]);
    setSlots({});
    setDoctor(null);
    setDate("");
    setTime("");
    setPatientName("");
    setMobile("");
    setInputValue("");
    setInputError("");
    setBusy(false);
  };

  const beginTriage = async () => {
    setBusy(true);
    setPhase("loading-triage");
    setAnswers({});
    setPicked([]);
    setInputError("");
    try {
      const response = await getTriageStep({});
      setStep(response.step);
      setPhase("triage");
      appendBotMessage(
        {
          text: response.step.question,
          options: response.step.options.map((option) => ({
            label: option.label,
            value: option.id,
          })),
          multiSelect: response.step.multi,
          payload: { stepId: response.step.id },
        },
        true,
      );
    } catch (error) {
      setPhase("welcome");
      setActiveMessageId(WELCOME_MESSAGE.id);
      setInputError(error.message || "Could not start the symptom questions.");
    } finally {
      setBusy(false);
    }
  };

  const showDoctors = async () => {
    setBusy(true);
    setPhase("loading-doctors");
    setInputValue("");
    setInputError("");
    try {
      const availableDoctors = await getDoctors();
      setDoctors(availableDoctors);
      setPhase("doctors");
      if (availableDoctors.length) {
        appendBotMessage(
          {
            type: "doctors",
            text: "Which doctor would you like to see? You can choose a card below or search by name or specialty.",
            payload: { doctors: availableDoctors },
          },
          true,
        );
      } else {
        appendBotMessage(
          {
            text: "I couldn’t find any doctors to show right now. Please try again later.",
            options: [{ label: "Start over", value: "start-over" }],
          },
          true,
        );
      }
    } catch (error) {
      setPhase("doctors");
      setInputError(error.message || "Could not load the doctor list.");
      appendBotMessage({
        text: "I’m having trouble loading the doctor list. You can try searching again or start over.",
        options: [{ label: "Start over", value: "start-over" }],
      }, true);
    } finally {
      setBusy(false);
    }
  };

  const openTriageStep = (nextStep) => {
    setStep(nextStep);
    setPicked([]);
    appendBotMessage(
      {
        text: `Thanks for sharing. ${nextStep.question}`,
        options: nextStep.options.map((option) => ({
          label: option.label,
          value: option.id,
        })),
        multiSelect: nextStep.multi,
        payload: { stepId: nextStep.id },
      },
      true,
    );
  };

  const submitTriageSelection = async (message, selection) => {
    if (!step || !selection.length || busy) return;
    const selectedLabels = message.options
      .filter((option) => selection.includes(option.value))
      .map((option) => option.label);
    recordChoice(message, selectedLabels.join(", "), selection);
    setPicked([]);
    setBusy(true);
    try {
      const response = await submitTriageAnswer(answers, step.id, selection);
      if (response.status === "emergency") {
        setPhase("urgent");
        appendBotMessage(
          {
            type: "urgent",
            text: response.message.replaceAll("**", ""),
            payload: { flags: response.flags },
            options: [
              { label: "View all doctors", value: "view-doctors" },
              { label: "Start over", value: "start-over" },
            ],
          },
          true,
        );
        setStep(null);
        return;
      }

      setAnswers(response.answers);
      if (response.status === "question") {
        setPhase("triage");
        openTriageStep(response.step);
        return;
      }

      setStep(null);
      setPhase("recommendations");
      const result = response.result;
      appendBotMessage(
        {
          type: "recommendations",
          text: result.no_match
            ? "I’ve reviewed your answers, but couldn’t find a suitable match in our doctor list. You can still browse all available doctors."
            : "I’ve reviewed your answers. These doctors may be a good fit for your needs.",
          payload: result,
          options: [
            { label: "View all doctors", value: "view-doctors" },
            { label: "Start over", value: "start-over" },
          ],
        },
        true,
      );
    } catch (error) {
      setActiveMessageId(message.id);
      setPicked(selection);
      setInputError(error.message || "I couldn’t submit that selection. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const selectDoctor = async (selectedDoctor, message) => {
    if (busy || message.id !== activeMessageId) return;
    recordChoice(message, selectedDoctor.name, [selectedDoctor.name]);
    setDoctor(selectedDoctor);
    setSlots({});
    setDate("");
    setTime("");
    setBusy(true);
    setPhase("loading-slots");
    setInputError("");
    try {
      const response = await getSlots(selectedDoctor.name);
      const availableDates = Object.keys(response.slots || {}).sort();
      setSlots(response.slots || {});
      if (!availableDates.length) {
        setPhase("no-slots");
        appendBotMessage(
          {
            text: `Sorry, there are no available appointment times for ${displayDoctorName(selectedDoctor.name)} right now.`,
            options: [
              { label: "View all doctors", value: "view-doctors" },
              { label: "Start over", value: "start-over" },
            ],
          },
          true,
        );
        return;
      }
      setPhase("dates");
      appendBotMessage(
        {
          text: `Which date works best for your visit with ${displayDoctorName(selectedDoctor.name)}?`,
          options: availableDates.map((availableDate) => ({
            label: formatDate(availableDate),
            value: availableDate,
          })),
          payload: { dates: availableDates },
        },
        true,
      );
    } catch (error) {
      setPhase("no-slots");
      setInputError(error.message || "Could not load appointment times.");
      appendBotMessage(
        {
          text: `I couldn’t load the available times for ${displayDoctorName(selectedDoctor.name)}. You can view the doctor list and choose another.`,
          options: [
            { label: "View all doctors", value: "view-doctors" },
            { label: "Start over", value: "start-over" },
          ],
        },
        true,
      );
    } finally {
      setBusy(false);
    }
  };

  const selectDate = (message, selectedDate) => {
    recordChoice(message, formatDate(selectedDate), [selectedDate]);
    setDate(selectedDate);
    const availableTimes = slots[selectedDate] || [];
    setPhase("times");
    appendBotMessage(
      {
        text: "What time slot would you prefer?",
        options: availableTimes.map((availableTime) => ({
          label: availableTime,
          value: availableTime,
        })),
      },
      true,
    );
  };

  const selectTime = (message, selectedTime) => {
    recordChoice(message, selectedTime, [selectedTime]);
    setTime(selectedTime);
    setPhase("name");
    setInputValue("");
    setInputError("");
    appendBotMessage({ text: "Got it! What is the patient’s full name?" }, true);
  };

  const submitPatientInput = (event) => {
    event.preventDefault();
    if (busy) return;
    const value = inputValue.trim();
    if (!value) return;

    if (phase === "doctors") {
      const matchingDoctors = doctors.filter((item) =>
        [item.name, item.specialization, item.education]
          .filter(Boolean)
          .some((field) => field.toLowerCase().includes(value.toLowerCase())),
      );
      const activeMessage = messages.find((message) => message.id === activeMessageId);
      if (activeMessage) completeMessage(activeMessage.id, ["search"]);
      recordUserMessage(`Search: ${value}`, activeMessageId);
      setInputValue("");
      setInputError("");
      setPhase("doctors");
      appendBotMessage(
        {
          type: "doctors",
          text: matchingDoctors.length
            ? `Here ${matchingDoctors.length === 1 ? "is" : "are"} the doctor${matchingDoctors.length === 1 ? "" : "s"} matching “${value}”.`
            : `I couldn’t find a doctor matching “${value}”. Try another search or view the full list.`,
          payload: { doctors: matchingDoctors },
          options: matchingDoctors.length
            ? []
            : [
                { label: "Show all doctors", value: "all-doctors" },
                { label: "Start over", value: "start-over" },
              ],
        },
        true,
      );
      return;
    }

    if (phase === "name") {
      if (!/^[A-Za-z][A-Za-z .'-]*$/.test(value)) {
        setInputError("Please enter a valid full name using letters.");
        return;
      }
      if (activeMessageId) completeMessage(activeMessageId, [value]);
      recordUserMessage(value, activeMessageId);
      setPatientName(value);
      setInputValue("");
      setInputError("");
      setPhase("mobile");
      appendBotMessage(
        {
          text: `Thanks, ${value}. What is the best mobile number to send your appointment confirmation?`,
        },
        true,
      );
      return;
    }

    if (phase === "mobile") {
      if (!/^\d{10}$/.test(value)) {
        setInputError("Please enter a valid 10-digit mobile number.");
        return;
      }
      if (activeMessageId) completeMessage(activeMessageId, [value]);
      recordUserMessage(value, activeMessageId);
      setMobile(value);
      setInputValue("");
      setInputError("");
      setPhase("review");
      appendBotMessage(
        {
          type: "summary",
          text: "Please confirm your booking details:",
          payload: {
            doctor: displayDoctorName(doctor?.name),
            date: formatDate(date),
            time,
            patientName,
            mobile: value,
          },
          options: [
            { label: "Confirm Booking", value: "confirm-booking" },
            { label: "Start Over", value: "start-over" },
          ],
        },
        true,
      );
    }
  };

  const confirmBooking = async (message) => {
    recordChoice(message, "Confirm Booking", ["confirm-booking"]);
    setBusy(true);
    setPhase("booking");
    setInputError("");
    try {
      const response = await bookAppointment({
        doctor_name: doctor.name,
        date,
        time,
        patient_name: patientName,
        mobile,
      });
      setPhase("done");
      appendBotMessage(
        {
          type: "confirmation",
          text: "Your appointment is confirmed! Please arrive 10 minutes early. We look forward to seeing you.",
          payload: response.appointment,
          options: [{ label: "Book another appointment", value: "book-another" }],
        },
        true,
      );
    } catch (error) {
      setPhase("review");
      setInputError(error.message || "Could not confirm the appointment.");
      appendBotMessage(
        {
          text: "I couldn’t complete the booking. Please check the details and try again.",
          options: [
            { label: "Confirm Booking", value: "confirm-booking" },
            { label: "Start Over", value: "start-over" },
          ],
        },
        true,
      );
    } finally {
      setBusy(false);
    }
  };

  const handleQuickReply = (message, option) => {
    if (busy || message.id !== activeMessageId) return;
    if (message.multiSelect) {
      setPicked((current) =>
        current.includes(option.value)
          ? current.filter((value) => value !== option.value)
          : [...current, option.value],
      );
      return;
    }

    if (option.value === "start-over" || option.value === "book-another") {
      resetConversation();
      return;
    }

    if (phase === "welcome") {
      recordChoice(message, option.label, [option.value]);
      if (option.value === "triage") {
        beginTriage();
      } else {
        showDoctors();
      }
      return;
    }

    if (phase === "triage") {
      submitTriageSelection(message, [option.value]);
      return;
    }

    if (phase === "dates") {
      selectDate(message, option.value);
      return;
    }

    if (phase === "times") {
      selectTime(message, option.value);
      return;
    }

    if (option.value === "view-doctors") {
      recordChoice(message, option.label, [option.value]);
      showDoctors();
      return;
    }

    if (phase === "doctors" && option.value === "all-doctors") {
      recordChoice(message, option.label, [option.value]);
      appendBotMessage(
        {
          type: "doctors",
          text: "Here is the full doctor list. Who would you like to see?",
          payload: { doctors },
        },
        true,
      );
      return;
    }

    if (phase === "review" && option.value === "confirm-booking") {
      confirmBooking(message);
    }
  };

  const handleDoctorSelect = (message, selectedDoctor) => {
    if (message.id !== activeMessageId || busy) return;
    selectDoctor(selectedDoctor, message);
  };

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy, picked]);

  useEffect(() => {
    if (["doctors", "name", "mobile"].includes(phase)) {
      inputRef.current?.focus();
    }
  }, [phase]);

  const inputEnabled = ["doctors", "name", "mobile"].includes(phase);
  const inputPlaceholder = phase === "doctors"
    ? "Search doctors by name or specialty…"
    : phase === "name"
      ? "Type the patient’s full name…"
      : "Enter 10-digit mobile number…";

  return (
    <main className="chat-app">
      <Header onReset={resetConversation} busy={busy} />
      <section
        className="chat-transcript"
        role="log"
        aria-label="Conversation with the clinic assistant"
        aria-live="polite"
      >
        {messages.map((message) => (
          <ChatMessage
            key={message.id}
            message={message}
            active={message.id === activeMessageId}
            selectedValues={
              message.id === activeMessageId
                ? picked
                : Array.isArray(message.answered)
                  ? message.answered
                  : []
            }
            busy={busy}
            onOption={handleQuickReply}
            onDoctor={handleDoctorSelect}
            onConfirmMulti={(message) => submitTriageSelection(message, picked)}
          />
        ))}
        {busy && <TypingIndicator />}
        {inputError && <p className="chat-error" role="alert">{inputError}</p>}
        <div ref={chatEndRef} />
      </section>

      {inputEnabled && (
        <form className="chat-composer" onSubmit={submitPatientInput}>
          <input
            ref={inputRef}
            type={phase === "mobile" ? "tel" : "text"}
            inputMode={phase === "mobile" ? "numeric" : undefined}
            autoComplete={phase === "name" ? "name" : phase === "mobile" ? "tel" : "off"}
            value={inputValue}
            onChange={(event) => {
              const nextValue = phase === "mobile"
                ? event.target.value.replace(/\D/g, "").slice(0, 10)
                : event.target.value;
              setInputValue(nextValue);
              if (inputError) setInputError("");
            }}
            placeholder={inputPlaceholder}
            aria-label={inputPlaceholder}
            disabled={busy}
          />
          <Button type="submit" disabled={busy || !inputValue.trim()}>
            Send
          </Button>
        </form>
      )}
      {!inputEnabled && (
        <div className="chat-composer chat-composer-hint">
          <span>
            {phase === "booking"
              ? "Confirming your appointment…"
              : "Choose an option above to continue."}
          </span>
        </div>
      )}
      <p className="chat-disclaimer">
        This is not a diagnosis or medical advice. For emergencies, contact your local emergency service.
      </p>
    </main>
  );
}

export default App;
