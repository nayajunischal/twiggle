import { useEffect, useRef, useState, type FormEvent } from "react"
import { createRoot } from "react-dom/client"
import "@fontsource/ibm-plex-sans/latin-400.css"
import "@fontsource/ibm-plex-sans/latin-600.css"
import "@fontsource/ibm-plex-mono/latin-500.css"
import "./theme.css"
import "./desk.css"

type Ticket = {
  id: number
  customer: string
  subject: string
  urgent: boolean
  resolved: boolean
  version: number
}
type Sheet = { created: string; urgent: number; open: number; lines: string[] }

async function api<T>(path: string, method = "GET", data?: unknown): Promise<T> {
  const response = await fetch(`/api/${path}`, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
    signal: AbortSignal.timeout(8000),
  })
  if (response.status === 409) throw new Error("Ticket changed elsewhere. Refresh the queue and retry.")
  if (!response.ok) throw new Error("Request failed. Check the Relay server and try again.")
  return response.json()
}

function Handoff({ count, busy }: { count: number; busy: boolean }) {
  const [sheet, setSheet] = useState<Sheet>()
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState("")
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => controller.current?.abort(), [])

  async function generate() {
    const job = new AbortController()
    controller.current = job
    setPending(true)
    setMessage("")
    try {
      const { id } = await api<{ id: string }>("handoffs", "POST")
      for (let attempt = 0; attempt < 30 && !job.signal.aborted; attempt++) {
        const { sheet } = await api<{ sheet: Sheet | null }>(`handoffs/${id}`)
        if (sheet) {
          setSheet(sheet)
          return
        }
        await new Promise(resolve => setTimeout(resolve, 400))
      }
      setMessage("The worker took too long. Try generating again.")
    } catch {
      setMessage("Couldn’t generate a handoff. Check the worker and try again.")
    } finally {
      setPending(false)
    }
  }

  async function copy() {
    if (!sheet) return
    try {
      await navigator.clipboard.writeText([
        `Shift handoff · ${sheet.open} open · ${sheet.urgent} urgent`,
        ...sheet.lines.map((line, i) => i < sheet.urgent ? `Urgent: ${line}` : line),
      ].join("\n"))
      setMessage("Copied to clipboard.")
    } catch {
      setMessage("Clipboard unavailable. Select the sheet text to copy it.")
    }
  }

  return <aside aria-labelledby="handoff">
    <div className="sheet">
      <header><span className="label">Shift report</span><span aria-hidden="true">↗</span></header>
      <h2 id="handoff">Handoff sheet</h2>
      {sheet ? <>
        <p>{sheet.open} open · {sheet.urgent} urgent · {new Date(sheet.created).toLocaleTimeString()}</p>
        <ol>
          {sheet.lines.map((line, i) => <li key={line}>
            {i < sheet.urgent && <strong className="urgent">Urgent </strong>}{line}
          </li>)}
        </ol>
        <button className="primary" onClick={copy}>Copy handoff</button>
      </> : <>
        <p>{count ? "Prepare a summary of all open tickets for the next shift, with urgent requests first."
          : "No open tickets to hand off."}</p>
        <button className="primary" disabled={!count || pending || busy} onClick={generate}>
          {pending ? "Preparing handoff…" : "Generate handoff"}
        </button>
      </>}
      <div role="status">{message}</div>
    </div>
  </aside>
}

function Desk() {
  const [tickets, setTickets] = useState<Ticket[]>()
  const [filter, setFilter] = useState("Open")
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const dialog = useRef<HTMLDialogElement>(null)
  const open = tickets?.filter(ticket => !ticket.resolved) ?? []
  const groups: Record<string, Ticket[]> = {
    Open: open,
    Urgent: open.filter(ticket => ticket.urgent),
    Resolved: tickets?.filter(ticket => ticket.resolved) ?? [],
  }

  async function refresh() {
    setBusy(true)
    setError("")
    setNotice("")
    try {
      setTickets(await api<Ticket[]>("tickets"))
    } catch {
      setError("Couldn’t load the queue. Check the API and refresh.")
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => { void refresh() }, [])

  async function save(data: object, id?: number) {
    setBusy(true)
    setError("")
    setNotice("")
    try {
      const saved = await api<Ticket>(id ? `tickets/${id}` : "tickets", id ? "PATCH" : "POST", data)
      setTickets(current => [saved, ...(current ?? []).filter(t => t.id !== saved.id)]
        .sort((a, b) => Number(b.urgent) - Number(a.urgent) || b.id - a.id))
      setNotice(`Ticket #${saved.id} ${id ? saved.resolved ? "resolved" : "reopened" : "created"}.`)
      if (!id) {
        dialog.current?.close()
        setFilter("Open")
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Couldn’t save the ticket. Please retry.")
    } finally {
      setBusy(false)
    }
  }

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    void save({ customer: data.get("customer"), subject: data.get("subject"), urgent: data.has("urgent") })
  }

  return <>
    <div className="bar"><div className="wrap">
      <strong><svg aria-hidden="true" width="33" height="24" viewBox="0 0 33 24">
        <path fill="currentColor" d="M0 1h9l8 11-8 11H0l8-11zm14 0h9l8 11-8 11h-9l8-11z"/>
      </svg>Relay</strong>
      <span>Support desk</span>
      <button disabled={busy} onClick={refresh}>{busy ? "Working…" : "Refresh"}</button>
    </div></div>
    <main className="wrap">
      <div className="title">
        <h1>Ticket queue</h1>
        <button className="new" disabled={busy || !tickets}
          onClick={() => { setError(""); dialog.current?.showModal() }}>+ New ticket</button>
      </div>
      {error && !dialog.current?.open && <p role="alert">{error}</p>}
      <div className="columns">
        <section aria-label="Tickets">
          <div className="filters">
            {Object.entries(groups).map(([name, items]) => <button key={name} aria-pressed={name === filter}
              onClick={() => { setNotice(""); setFilter(name) }}>{name} <span>{items.length}</span></button>)}
          </div>
          <div className="sr" role="status">{notice}</div>
          {groups[filter].map(ticket => <article key={ticket.id}>
            <span className="number">#{ticket.id}</span>
            <div>
              <div className="client">{ticket.customer}
                {ticket.urgent && !ticket.resolved && <strong className="urgent">Urgent</strong>}
              </div>
              <h2>{ticket.subject}</h2>
            </div>
            <button disabled={busy} aria-label={`${ticket.resolved ? "Reopen" : "Resolve"} ticket ${ticket.id}`}
              onClick={() => save({ version: ticket.version, resolved: !ticket.resolved }, ticket.id)}>
              {ticket.resolved ? "Reopen" : "Resolve"}
            </button>
          </article>)}
          {!groups[filter].length && <p>{tickets ? `No ${filter.toLowerCase()} tickets.` :
            busy ? "Loading tickets…" : "Queue unavailable."}</p>}
        </section>
        {tickets && <Handoff key={tickets.map(t => `${t.id}:${t.version}`).join(",")} count={open.length} busy={busy} />}
      </div>
    </main>
    <dialog ref={dialog} aria-labelledby="new" onCancel={event => { if (busy) event.preventDefault() }}
      onClose={() => { setError(""); dialog.current?.querySelector("form")?.reset() }}>
      <form onSubmit={create}>
        <h2 id="new">New ticket</h2>
        <label>Customer<input required pattern=".*\S.*" maxLength={64} name="customer" /></label>
        <label>Subject<input required pattern=".*\S.*" maxLength={140} name="subject" /></label>
        <label><input type="checkbox" name="urgent" /> Urgent</label>
        {error && <p role="alert">{error}</p>}
        <footer>
          <button type="button" disabled={busy} onClick={() => dialog.current?.close()}>Cancel</button>
          <button className="primary" disabled={busy}>{busy ? "Creating…" : "Create ticket"}</button>
        </footer>
      </form>
    </dialog>
  </>
}

createRoot(document.getElementById("root")!).render(<Desk />)
