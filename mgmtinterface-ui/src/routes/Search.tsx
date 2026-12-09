import {useEffect, useRef, useState, type FormEvent} from 'react'
import ReactMarkdown, {type Components} from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {Link, useSearchParams} from 'react-router-dom'
import {ask, examples, SearchError, type Answer} from '../api/search'
import {Button} from '../components/ui/Button'
import {Card} from '../components/ui/Card'
import {SearchInput} from '../components/ui/SearchInput'
import {parentOf} from '../lib/paths'
import {browsePath} from '../lib/quotePath'

/** The folder of a dataset's path, where the data browser shows it. */
function folderOf(path: string): string {
    return parentOf(path) ?? '/'
}

/**
 * The answer's elements in the app's tokens. A path in backticks (`/projects/x/a.tif`)
 * links to its folder in the data browser; other links open outside the app.
 */
const components: Components = {
    p: ({children}) => <p className="my-2 first:mt-0 last:mb-0">{children}</p>,
    ul: ({children}) => <ul className="my-2 list-disc pl-5">{children}</ul>,
    ol: ({children}) => <ol className="my-2 list-decimal pl-5">{children}</ol>,
    li: ({children}) => <li className="my-1">{children}</li>,
    strong: ({children}) => <strong className="font-semibold text-fg">{children}</strong>,
    code: ({children}) => {
        const text = String(children)
        const code = (
            <code className="rounded bg-surface-muted px-1 py-0.5 font-mono text-[13px] text-fg">{text}</code>
        )
        if (!text.startsWith('/') || text.includes('\n')) return code
        return (
            <Link to={browsePath(folderOf(text))} title={`Open ${folderOf(text)} in the data browser`}
                  className="underline decoration-primary/40 underline-offset-2 hover:decoration-primary">
                {code}
            </Link>
        )
    },
    a: ({href, children}) => !href ? <span>{children}</span> : (
        <a href={href} target="_blank" rel="noopener noreferrer"
           className="text-primary underline decoration-primary/40 underline-offset-2 hover:decoration-primary">
            {children}
        </a>
    ),
}

/** Seconds since `since`, counted up once a second while waiting. */
function useElapsed(since: number | null): number {
    const [now, setNow] = useState(() => Date.now())
    useEffect(() => {
        if (since === null) return
        const timer = setInterval(() => setNow(Date.now()), 1000)
        return () => clearInterval(timer)
    }, [since])
    return since === null ? 0 : Math.max(0, Math.floor((now - since) / 1000))
}

/**
 * The search: a question in plain words, answered by AI mode from the index of the
 * data tree, with the datasets it found linked into the data browser. The question
 * is in the address (`?q=`), so a search can be passed on as a link.
 */
export function Search() {
    const [params, setParams] = useSearchParams()
    const question = params.get('q') ?? ''
    const [draft, setDraft] = useState(question)
    const [answer, setAnswer] = useState<Answer | null>(null)
    const [error, setError] = useState<string | null>(null)
    const [started, setStarted] = useState<number | null>(null)
    const [suggestions, setSuggestions] = useState<string[]>([])
    const elapsed = useElapsed(started)
    const asked = useRef<string | null>(null)

    useEffect(() => {
        let live = true
        void examples().then((list) => live && setSuggestions(list))
        return () => {
            live = false
        }
    }, [])

    useEffect(() => {
        if (!question || asked.current === question) return
        asked.current = question
        const controller = new AbortController()
        setAnswer(null)
        setError(null)
        setStarted(Date.now())
        ask(question, controller.signal)
            .then(setAnswer)
            .catch((err: unknown) => {
                if (err instanceof DOMException && err.name === 'AbortError') return
                setError(err instanceof SearchError ? err.message : 'The search failed.')
            })
            .finally(() => setStarted(null))
        return () => {
            controller.abort()
            asked.current = null
        }
    }, [question])

    function submit(event: FormEvent) {
        event.preventDefault()
        const text = draft.trim()
        if (text) setParams({q: text})
    }

    function pick(example: string) {
        setDraft(example)
        setParams({q: example})
    }

    return (
        <div className="mx-auto max-w-270 px-6 py-8">
            <h1 className="mb-1 text-2xl font-bold text-fg">Search</h1>
            <p className="mb-5 text-sm text-fg-muted">
                Ask in your own words for files and data: by person, topic, kind of file,
                instrument or date. The answer lists what it found, with links into the data
                browser.
            </p>
            <form onSubmit={submit} className="flex gap-2.5" role="search">
                <SearchInput
                    className="flex-1"
                    type="search"
                    aria-label="Question"
                    placeholder="e.g. my latest slides on the RDM challenge"
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                />
                <Button type="submit" disabled={!draft.trim() || started !== null}>Search</Button>
            </form>
            {suggestions.length > 0 && !question && (
                <div className="mt-4">
                    <p className="mb-2 text-xs font-medium uppercase tracking-wide text-fg-subtle">Try</p>
                    <div className="flex flex-wrap gap-2">
                        {suggestions.map((example) => (
                            <button key={example} type="button" onClick={() => pick(example)}
                                    className="rounded-full border border-default bg-surface px-3 py-1.5 text-sm text-fg-muted transition-colors hover:bg-surface-muted focus:outline-none focus:shadow-[0_0_0_3px_var(--ring)]">
                                {example}
                            </button>
                        ))}
                    </div>
                </div>
            )}
            {started !== null && (
                <p className="mt-6 text-sm text-fg-muted" role="status">
                    Searching… {elapsed} s. An answer takes from a few seconds to about a minute.
                </p>
            )}
            {error && <p className="mt-6 text-sm text-danger" role="alert">{error}</p>}
            {answer && (
                <Card className="mt-6 p-5 text-[15px] leading-relaxed text-fg-muted">
                    <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
                        {answer.answer}
                    </ReactMarkdown>
                    <details className="mt-4 border-t border-default pt-3 text-xs text-fg-subtle">
                        <summary className="cursor-pointer">
                            How it searched ({answer.tools.length} {answer.tools.length === 1 ? 'search' : 'searches'}, {answer.seconds} s, {answer.model})
                        </summary>
                        <ul className="mt-2 space-y-1 font-mono">
                            {answer.tools.map((call, i) => (
                                <li key={i}>{call.tool} {JSON.stringify(call.arguments)}</li>
                            ))}
                        </ul>
                    </details>
                </Card>
            )}
        </div>
    )
}
