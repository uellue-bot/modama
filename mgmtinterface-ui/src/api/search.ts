/**
 * The search API (modama-search, python/search/ in this repository), served at
 * `/search-api`. AI mode answers a question with the index's searches as its
 * tools; that can take a minute.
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

export async function ask(question: string, signal?: AbortSignal): Promise<Answer> {
    let response: Response
    try {
        response = await fetch(`${SEARCH_API}/ask?question=${encodeURIComponent(question)}`, {
            method: 'POST',
            signal,
        })
    } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') throw err
        throw new SearchError('The search cannot be reached.')
    }
    if (!response.ok) throw new SearchError(`The search failed: ${await detail(response)}.`)
    return (await response.json()) as Answer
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
