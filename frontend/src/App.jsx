import { useCallback, useState } from "react";
import { createTrip, getTrip, getTripHistory, updateTrip } from "./api";
import "./App.css";

function addMinutes(date, minutes) {
  return new Date(date.getTime() + minutes * 60_000);
}

function toLocalInput(date) {
  const localDate = new Date(
    date.getTime() - date.getTimezoneOffset() * 60_000,
  );

  return localDate.toISOString().slice(0, 16);
}

function toISO(value, label) {
  const date = new Date(value);

  if (!value || Number.isNaN(date.getTime())) {
    throw new Error(`Please provide a valid ${label}.`);
  }

  return date.toISOString();
}

function createTripDefaults() {
  const now = new Date();
  now.setSeconds(0, 0);
  now.setMinutes(Math.ceil(now.getMinutes() / 5) * 5);

  return {
    scheduledArrival: toLocalInput(addMinutes(now, 90)),
    estimatedArrival: toLocalInput(addMinutes(now, 95)),
    connectingDeparture: toLocalInput(addMinutes(now, 150)),
    transferMinutes: "20",
    uncertaintyMinutes: "5",
    sourceType: "MANUAL",
  };
}

function formatDateTime(value) {
  if (!value) return "Not available";

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) return "Invalid date";

  return date.toLocaleString(undefined, {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function formatMinutes(value) {
  if (value === null || value === undefined) return "—";
  return `${Number(value).toFixed(0)} min`;
}

function humanize(value) {
  if (!value) return "UNKNOWN";
  return value.replaceAll("_", " ");
}

function App() {
  const [tripForm, setTripForm] = useState(createTripDefaults);
  const [updateForm, setUpdateForm] = useState({
    estimatedArrival: "",
    uncertaintyMinutes: "5",
    sourceType: "MANUAL",
  });

  const [tripIdInput, setTripIdInput] = useState("");
  const [trip, setTrip] = useState(null);
  const [estimate, setEstimate] = useState(null);
  const [risk, setRisk] = useState(null);
  const [history, setHistory] = useState([]);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadTrip = useCallback(async (tripId) => {
    const [tripResult, historyResult] = await Promise.all([
      getTrip(tripId),
      getTripHistory(tripId),
    ]);

    setTrip(tripResult.trip);
    setEstimate(tripResult.currentEstimate);
    setRisk(tripResult.risk);
    setHistory(historyResult.observations || []);
    setTripIdInput(tripId);

    setUpdateForm({
      estimatedArrival: toLocalInput(
        new Date(tripResult.currentEstimate.estimatedArrival),
      ),
      uncertaintyMinutes: String(tripResult.currentEstimate.uncertaintyMinutes),
      sourceType: tripResult.currentEstimate.sourceType,
    });

    return tripResult;
  }, []);

  async function handleCreate(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");

    try {
      const payload = {
        scheduledArrival: toISO(tripForm.scheduledArrival, "scheduled arrival"),
        estimatedArrival: toISO(tripForm.estimatedArrival, "estimated arrival"),
        connectingDeparture: toISO(
          tripForm.connectingDeparture,
          "connecting departure",
        ),
        transferMinutes: Number(tripForm.transferMinutes),
        uncertaintyMinutes: Number(tripForm.uncertaintyMinutes),
        sourceType: tripForm.sourceType,
      };

      const result = await createTrip(payload);
      await loadTrip(result.trip.tripId);

      setNotice("Your connection assessment has been created.");
    } catch (err) {
      setError(err.message || "Unable to create the connection.");
    } finally {
      setBusy(false);
    }
  }

  async function handleLoad(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");

    try {
      const id = tripIdInput.trim();

      if (!id) {
        throw new Error("Enter a trip ID to retrieve a connection.");
      }

      await loadTrip(id);
      setNotice("Trip successfully retrieved.");
    } catch (err) {
      setError(err.message || "Unable to retrieve the trip.");
    } finally {
      setBusy(false);
    }
  }

  async function handleUpdate(event) {
    event.preventDefault();

    if (!trip) return;

    setBusy(true);
    setError("");
    setNotice("");

    try {
      const payload = {
        estimatedArrival: toISO(
          updateForm.estimatedArrival,
          "updated estimated arrival",
        ),
        uncertaintyMinutes: Number(updateForm.uncertaintyMinutes),
        sourceType: updateForm.sourceType,
      };

      await updateTrip(trip.tripId, payload);
      await loadTrip(trip.tripId);

      setNotice("ETA updated and connection risk recalculated.");
    } catch (err) {
      setError(err.message || "Unable to update the estimate.");
    } finally {
      setBusy(false);
    }
  }

  const riskCode = risk?.risk || "UNKNOWN";
  const riskClass =
    {
      SAFE: "safe",
      AT_RISK: "at-risk",
      CRITICAL: "critical",
      LIKELY_MISSED: "missed",
    }[riskCode] || "unknown";

  const freshnessCode = risk?.dataFreshness || "UNKNOWN";
  const freshnessClass = freshnessCode.toLowerCase();

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="Fog Mode home">
          <span className="brand-mark">F</span>
          <span className="brand-copy">
            <strong>FOG MODE</strong>
            <small>CONNECTION INTELLIGENCE</small>
          </span>
        </a>

        <div className="topbar-meta">
          <span className="local-indicator" />
          <span>LOCAL ENVIRONMENT</span>
          <span className="topbar-divider">/</span>
          <span>PASSENGER VIEW</span>
        </div>
      </header>

      <main className="page-content">
        <section className="hero-section">
          <div className="eyebrow">
            <span className="eyebrow-line" />
            RAIL CONNECTION RISK
          </div>

          <h1>
            Make your next connection
            <span> with clarity.</span>
          </h1>

          <p>
            Understand your transfer window, track arrival estimates, and see
            how uncertainty affects your next connection.
          </p>
        </section>

        {error && (
          <div className="alert alert-error" role="alert">
            <strong>Something needs attention</strong>
            <span>{error}</span>
            <button onClick={() => setError("")} aria-label="Dismiss error">
              ×
            </button>
          </div>
        )}

        {notice && (
          <div className="alert alert-success" role="status">
            <span>{notice}</span>
            <button onClick={() => setNotice("")} aria-label="Dismiss message">
              ×
            </button>
          </div>
        )}

        <div className="dashboard-grid">
          <aside className="sidebar">
            <section className="panel form-panel">
              <div className="panel-heading">
                <span className="step-number">01 / PLAN</span>
                <h2>Build a connection</h2>
                <p>Enter the timing details for your two-train journey.</p>
              </div>

              <form onSubmit={handleCreate} className="form-stack">
                <label className="field">
                  <span>Scheduled arrival</span>
                  <input
                    type="datetime-local"
                    required
                    value={tripForm.scheduledArrival}
                    onChange={(event) =>
                      setTripForm({
                        ...tripForm,
                        scheduledArrival: event.target.value,
                      })
                    }
                  />
                </label>

                <label className="field">
                  <span>Estimated arrival</span>
                  <input
                    type="datetime-local"
                    required
                    value={tripForm.estimatedArrival}
                    onChange={(event) =>
                      setTripForm({
                        ...tripForm,
                        estimatedArrival: event.target.value,
                      })
                    }
                  />
                </label>

                <label className="field">
                  <span>Connecting train departure</span>
                  <input
                    type="datetime-local"
                    required
                    value={tripForm.connectingDeparture}
                    onChange={(event) =>
                      setTripForm({
                        ...tripForm,
                        connectingDeparture: event.target.value,
                      })
                    }
                  />
                </label>

                <div className="field-row">
                  <label className="field">
                    <span>Transfer time</span>
                    <div className="input-with-suffix">
                      <input
                        type="number"
                        min="0"
                        step="1"
                        required
                        value={tripForm.transferMinutes}
                        onChange={(event) =>
                          setTripForm({
                            ...tripForm,
                            transferMinutes: event.target.value,
                          })
                        }
                      />
                      <span>min</span>
                    </div>
                  </label>

                  <label className="field">
                    <span>Uncertainty</span>
                    <div className="input-with-suffix">
                      <input
                        type="number"
                        min="0"
                        step="1"
                        required
                        value={tripForm.uncertaintyMinutes}
                        onChange={(event) =>
                          setTripForm({
                            ...tripForm,
                            uncertaintyMinutes: event.target.value,
                          })
                        }
                      />
                      <span>min</span>
                    </div>
                  </label>
                </div>

                <label className="field">
                  <span>Estimate source</span>
                  <select
                    value={tripForm.sourceType}
                    onChange={(event) =>
                      setTripForm({
                        ...tripForm,
                        sourceType: event.target.value,
                      })
                    }
                  >
                    <option value="MANUAL">Manual estimate</option>
                    <option value="SIMULATED">Simulated estimate</option>
                  </select>
                </label>

                <button
                  className="primary-button"
                  type="submit"
                  disabled={busy}
                >
                  {busy ? "Processing..." : "Assess connection"}
                  <span aria-hidden="true">→</span>
                </button>
              </form>

              <div className="form-footnote">
                <span className="footnote-dot" />
                Manual and simulated sources only. No live train feed is
                connected.
              </div>
            </section>

            <section className="panel retrieve-panel">
              <div className="panel-heading compact-heading">
                <span className="step-number">02 / RESUME</span>
                <h2>Retrieve a trip</h2>
                <p>Open an existing connection using its trip ID.</p>
              </div>

              <form onSubmit={handleLoad} className="retrieve-form">
                <input
                  type="text"
                  placeholder="Enter trip ID"
                  value={tripIdInput}
                  onChange={(event) => setTripIdInput(event.target.value)}
                  aria-label="Trip ID"
                />
                <button
                  type="submit"
                  className="secondary-button"
                  disabled={busy}
                >
                  Load trip
                </button>
              </form>
            </section>
          </aside>

          <section className="main-column">
            {!trip ? (
              <section className="panel empty-state">
                <div className="empty-icon">↗</div>
                <span className="step-number">YOUR JOURNEY WORKSPACE</span>
                <h2>Your next connection starts here.</h2>
                <p>
                  Create a connection assessment to see your transfer window,
                  risk category, estimate source and update history.
                </p>
                <div className="empty-features">
                  <div>
                    <span>01</span>
                    <strong>Assess</strong>
                    <small>Calculate transfer buffers</small>
                  </div>
                  <div>
                    <span>02</span>
                    <strong>Monitor</strong>
                    <small>Update estimated arrival</small>
                  </div>
                  <div>
                    <span>03</span>
                    <strong>Understand</strong>
                    <small>Review the risk history</small>
                  </div>
                </div>
              </section>
            ) : (
              <>
                <section className={`risk-panel risk-${riskClass}`}>
                  <div className="risk-topline">
                    <span className="step-number">CONNECTION ASSESSMENT</span>
                    <span
                      className={`freshness-badge freshness-${freshnessClass}`}
                    >
                      <span />
                      {humanize(freshnessCode)} DATA
                    </span>
                  </div>

                  <div className="risk-main">
                    <div>
                      <span className="risk-caption">CURRENT RISK LEVEL</span>
                      <h2>{humanize(riskCode)}</h2>
                      <p>
                        {risk?.explanation ||
                          "Assessment based on the latest available arrival estimate."}
                      </p>
                    </div>

                    <div className={`risk-symbol symbol-${riskClass}`}>
                      {riskCode === "SAFE"
                        ? "✓"
                        : riskCode === "LIKELY_MISSED"
                          ? "!"
                          : "↗"}
                    </div>
                  </div>

                  <div className="risk-metrics">
                    <div className="risk-metric">
                      <span>Best-case buffer</span>
                      <strong>
                        {formatMinutes(risk?.bestCaseBufferMinutes)}
                      </strong>
                    </div>
                    <div className="risk-metric">
                      <span>Worst-case buffer</span>
                      <strong>
                        {formatMinutes(risk?.worstCaseBufferMinutes)}
                      </strong>
                    </div>
                    <div className="risk-metric">
                      <span>Required transfer</span>
                      <strong>
                        {formatMinutes(risk?.requiredTransferMinutes)}
                      </strong>
                    </div>
                    <div className="risk-metric">
                      <span>Estimate age</span>
                      <strong>
                        {risk?.dataAgeMinutes == null
                          ? "—"
                          : `${Number(risk.dataAgeMinutes).toFixed(0)} min`}
                      </strong>
                    </div>
                  </div>

                  <div className="risk-footline">
                    <span>
                      SOURCE <strong>{risk?.arrivalSource || "UNKNOWN"}</strong>
                    </span>
                    <span>
                      LAST ESTIMATE{" "}
                      <strong>{formatDateTime(estimate?.observedAt)}</strong>
                    </span>
                  </div>
                </section>

                <section className="panel journey-panel">
                  <div className="section-heading">
                    <div>
                      <span className="step-number">03 / JOURNEY</span>
                      <h2>Connection overview</h2>
                    </div>
                    <span className="trip-id">
                      ID · {trip.tripId.slice(0, 8)}
                    </span>
                  </div>

                  <div className="journey-times">
                    <div className="journey-point">
                      <span className="journey-dot arrival-dot" />
                      <div>
                        <small>INCOMING TRAIN</small>
                        <strong>{formatDateTime(trip.scheduledArrival)}</strong>
                        <span>Scheduled arrival</span>
                      </div>
                    </div>

                    <div className="journey-connector">
                      <span />
                      <small>{trip.transferMinutes} min transfer</small>
                      <span />
                    </div>

                    <div className="journey-point">
                      <span className="journey-dot departure-dot" />
                      <div>
                        <small>CONNECTING TRAIN</small>
                        <strong>
                          {formatDateTime(trip.connectingDeparture)}
                        </strong>
                        <span>Departure</span>
                      </div>
                    </div>
                  </div>

                  <div className="current-estimate">
                    <div>
                      <span className="step-number">
                        LATEST ESTIMATED ARRIVAL
                      </span>
                      <strong>
                        {formatDateTime(estimate?.estimatedArrival)}
                      </strong>
                    </div>
                    <span className="source-pill">
                      {estimate?.sourceType || "UNKNOWN"}
                    </span>
                  </div>
                </section>

                <div className="detail-grid">
                  <section className="panel update-panel">
                    <div className="panel-heading compact-heading">
                      <span className="step-number">04 / UPDATE</span>
                      <h2>Update arrival estimate</h2>
                      <p>
                        Submit a new estimate to recalculate connection risk.
                      </p>
                    </div>

                    <form onSubmit={handleUpdate} className="form-stack">
                      <label className="field">
                        <span>New estimated arrival</span>
                        <input
                          type="datetime-local"
                          required
                          value={updateForm.estimatedArrival}
                          onChange={(event) =>
                            setUpdateForm({
                              ...updateForm,
                              estimatedArrival: event.target.value,
                            })
                          }
                        />
                      </label>

                      <div className="field-row">
                        <label className="field">
                          <span>Uncertainty</span>
                          <div className="input-with-suffix">
                            <input
                              type="number"
                              min="0"
                              step="1"
                              required
                              value={updateForm.uncertaintyMinutes}
                              onChange={(event) =>
                                setUpdateForm({
                                  ...updateForm,
                                  uncertaintyMinutes: event.target.value,
                                })
                              }
                            />
                            <span>min</span>
                          </div>
                        </label>

                        <label className="field">
                          <span>Source</span>
                          <select
                            value={updateForm.sourceType}
                            onChange={(event) =>
                              setUpdateForm({
                                ...updateForm,
                                sourceType: event.target.value,
                              })
                            }
                          >
                            <option value="MANUAL">Manual</option>
                            <option value="SIMULATED">Simulated</option>
                          </select>
                        </label>
                      </div>

                      <button
                        className="primary-button"
                        type="submit"
                        disabled={busy}
                      >
                        {busy ? "Updating..." : "Recalculate risk"}
                        <span aria-hidden="true">→</span>
                      </button>
                    </form>
                  </section>

                  <section className="panel history-panel">
                    <div className="panel-heading compact-heading">
                      <span className="step-number">05 / HISTORY</span>
                      <h2>Estimate history</h2>
                      <p>
                        {history.length} recorded observation
                        {history.length === 1 ? "" : "s"}
                      </p>
                    </div>

                    {history.length === 0 ? (
                      <p className="history-empty">No observations recorded.</p>
                    ) : (
                      <div className="history-list">
                        {[...history].reverse().map((item) => (
                          <article
                            className="history-item"
                            key={item.updateId || "initial"}
                          >
                            <span className="history-marker" />
                            <div className="history-content">
                              <div className="history-title">
                                <strong>
                                  {item.isInitial
                                    ? "Initial estimate"
                                    : "ETA update"}
                                </strong>
                                <span className="source-pill">
                                  {item.sourceType}
                                </span>
                              </div>
                              <span>
                                {formatDateTime(item.estimatedArrival)}
                              </span>
                              <small>
                                Uncertainty: {item.uncertaintyMinutes} min
                                {" · "}
                                Recorded: {formatDateTime(item.observedAt)}
                              </small>
                            </div>
                          </article>
                        ))}
                      </div>
                    )}
                  </section>
                </div>
              </>
            )}
          </section>
        </div>
      </main>

      <footer className="app-footer">
        <span>
          FOG MODE <span className="footer-divider">/</span> CONNECTION
          INTELLIGENCE
        </span>
        <span>Prototype · Manual and simulated estimates</span>
      </footer>
    </div>
  );
}

export default App;
