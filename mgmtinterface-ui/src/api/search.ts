/**
 * The search API (modama-search, python/search/ in this repository), served at
 * `/search-api`. AI mode answers a question with the index's searches as its
 * tools; that can take a minute, so the answer comes as a stream of events: the
 * searches it runs with their first hits, then the answer piece by piece.
 */

export const SEARCH_API = '/search-api'

export interface ToolCall {
    tool: string
    arguments: Record<string, unknown>
}

export interface Answer {
    answer: string
    model: string
    seconds: number
    tools: ToolCall[]
}

/** One of the first hits of a search: shown at once, while the model works on. */
export interface Hit {
    path: string
    type: string | null
    modified: string | null
    description: string | null
}

/** What a search returned, in short: its first hits, or the first counts of an aggregate. */
export interface Glimpse {
    total?: number
    hits?: Hit[]
    counts?: {value: unknown; datasets: number}[]
    error?: string
}

/**
 * AI mode as it happens (python/search: `Agent.events`). `model`: a model starts,
 * all shown before is void; `search`: a search ran, text shown before it is void;
 * `text`: the next piece of the answer; `done` or `error` ends it.
 */
export type AskEvent =
    | {type: 'model'; model: string}
    | ({type: 'search'; result: Glimpse} & ToolCall)
    | {type: 'text'; text: string}
    | ({type: 'done'} & Answer)
    | {type: 'error'; detail: string}

/** What went wrong, in words for the page. */
export class SearchError extends Error {}

async function detail(response: Response): Promise<string> {
    try {
        const body = (await response.json()) as {detail?: unknown}
        if (typeof body.detail === 'string') return body.detail
    } catch {
        // not JSON: a proxy's error page
    }
    return `the search answered ${response.status}`
}

/**
 * Ask AI mode; `onEvent` gets each event as it arrives. Resolves with the answer,
 * rejects with a SearchError (or the AbortError of `signal`).
 */
export async function ask(
    question: string,
    onEvent: (event: AskEvent) => void,
    signal?: AbortSignal,
): Promise<Answer> {
    const lost = () => new SearchError('The search cannot be reached.')
    let response: Response
    try {
        response = await fetch(`${SEARCH_API}/ask/stream?question=${encodeURIComponent(question)}`, {
            method: 'POST',
            signal,
        })
    } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') throw err
        throw lost()
    }
    if (!response.ok || !response.body) throw new SearchError(`The search failed: ${await detail(response)}.`)

    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
    let pending = ''
    for (;;) {
        let chunk: ReadableStreamReadResult<string>
        try {
            chunk = await reader.read()
        } catch (err) {
            if (err instanceof DOMException && err.name === 'AbortError') throw err
            throw lost()
        }
        pending += chunk.value ?? ''
        const lines = pending.split('\n')
        pending = chunk.done ? '' : lines.pop()!
        for (const line of lines) {
            if (!line.trim()) continue
            let event: AskEvent
            try {
                event = JSON.parse(line) as AskEvent
            } catch {
                void reader.cancel()
                throw new SearchError('The search answered something unreadable.')
            }
            onEvent(event)
            if (event.type === 'error' || event.type === 'done') void reader.cancel()
            if (event.type === 'error') throw new SearchError(`The search failed: ${event.detail}.`)
            if (event.type === 'done') {
                const {answer, model, seconds, tools} = event
                return {answer, model, seconds, tools}
            }
        }
        if (chunk.done) throw new SearchError('The search stopped before it answered.')
    }
}

/** The deployment's example questions; none if they cannot be had. */
export async function examples(): Promise<string[]> {
    try {
        const response = await fetch(`${SEARCH_API}/examples`)
        if (!response.ok) return []
        const body = (await response.json()) as {examples?: unknown}
        return Array.isArray(body.examples) ? body.examples.filter((e) => typeof e === 'string') : []
    } catch {
        return []
    }
}
