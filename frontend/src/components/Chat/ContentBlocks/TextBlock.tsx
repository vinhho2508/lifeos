import React from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter'
import { oneDark } from 'react-syntax-highlighter/dist/esm/styles/prism'

interface TextBlockProps {
  text: string
}

const TextBlock: React.FC<TextBlockProps> = ({ text }) => {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm]}
      components={{
        code({ className, children }) {
          const match = /language-(\w+)/.exec(className || '')
          const isBlock = !!match || String(children).includes('\n')
          if (!isBlock) {
            return (
              <code className="rounded-md border border-border bg-surface-secondary px-1 py-px font-mono text-[0.85em]">
                {children}
              </code>
            )
          }
          const language = match ? match[1] : 'text'
          return (
            <SyntaxHighlighter
              style={oneDark}
              language={language}
              PreTag="div"
              className="my-3 rounded-lg text-[13px]"
            >
              {String(children).replace(/\n$/, '')}
            </SyntaxHighlighter>
          )
        },
        p({ children }) {
          return <p className="mb-3 last:mb-0">{children}</p>
        },
        ul({ children }) {
          return <ul className="mb-3 list-disc space-y-1 pl-5 marker:text-muted last:mb-0">{children}</ul>
        },
        ol({ children }) {
          return (
            <ol className="mb-3 list-decimal space-y-1 pl-5 marker:text-muted last:mb-0">{children}</ol>
          )
        },
        li({ children }) {
          return <li className="pl-1 [&>ol]:mb-0 [&>ol]:mt-1 [&>ul]:mb-0 [&>ul]:mt-1">{children}</li>
        },
        h1({ children }) {
          return <h1 className="mb-3 mt-6 text-xl font-semibold tracking-tight first:mt-0">{children}</h1>
        },
        h2({ children }) {
          return <h2 className="mb-2 mt-5 text-lg font-semibold tracking-tight first:mt-0">{children}</h2>
        },
        h3({ children }) {
          return <h3 className="mb-1.5 mt-4 text-base font-semibold first:mt-0">{children}</h3>
        },
        strong({ children }) {
          return <strong className="font-semibold text-foreground">{children}</strong>
        },
        hr() {
          return <hr className="my-5 border-border" />
        },
        a({ href, children }) {
          return (
            <a
              href={href}
              className="text-link underline underline-offset-2 hover:opacity-80"
              target="_blank"
              rel="noreferrer"
            >
              {children}
            </a>
          )
        },
        blockquote({ children }) {
          return (
            <blockquote className="my-3 border-l-2 border-border pl-4 text-muted">
              {children}
            </blockquote>
          )
        },
        table({ children }) {
          return (
            <div className="my-3 overflow-x-auto rounded-lg border border-border">
              <table className="min-w-full border-collapse text-sm [&_tr:last-child_td]:border-b-0">
                {children}
              </table>
            </div>
          )
        },
        thead({ children }) {
          return <thead className="bg-surface-secondary text-left">{children}</thead>
        },
        th({ children }) {
          return (
            <th className="border-b border-border px-3 py-2 font-medium text-foreground">{children}</th>
          )
        },
        td({ children }) {
          return <td className="border-b border-border px-3 py-2 align-top">{children}</td>
        },
      }}
    >
      {text}
    </ReactMarkdown>
  )
}

export default TextBlock
