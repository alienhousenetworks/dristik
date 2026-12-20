import { Fragment, type ReactNode } from 'react';

/** Bold and inline code only. Output is React text, so nothing from the model is ever run as HTML. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`|\*[^*\n]+\*)/g).map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) return <strong key={i}>{part.slice(2, -2)}</strong>;
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code key={i} className="rounded bg-canvas px-1 py-0.5 font-mono text-[12px]">
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith('*') && part.endsWith('*') && part.length > 2) return <em key={i}>{part.slice(1, -1)}</em>;
    return <Fragment key={i}>{part}</Fragment>;
  });
}

const BULLET = /^\s*(?:[-*•]|\d+[.)])\s+/;

/** Small markdown subset for chat answers: paragraphs, headings, lists, bold, code. */
export function ChatText({ children }: { children: string }) {
  const blocks = children.split(/\n{2,}/).filter((b) => b.trim());
  return (
    <div className="space-y-2 leading-relaxed">
      {blocks.map((block, i) => {
        const groups: { list: boolean; ordered: boolean; lines: string[] }[] = [];
        for (const line of block.split('\n')) {
          const list = BULLET.test(line);
          const prev = groups[groups.length - 1];
          if (prev && prev.list === list && !/^#{1,6}\s/.test(line)) prev.lines.push(line);
          else groups.push({ list, ordered: /^\s*\d/.test(line), lines: [line] });
        }
        return groups.map((g, j) => {
          const key = `${i}-${j}`;
          if (g.list) {
            const Tag = g.ordered ? 'ol' : 'ul';
            return (
              <Tag key={key} className={`space-y-1 pl-5 ${g.ordered ? 'list-decimal' : 'list-disc'}`}>
                {g.lines.map((l, k) => (
                  <li key={k}>{inline(l.replace(BULLET, ''))}</li>
                ))}
              </Tag>
            );
          }
          const first = g.lines[0] ?? '';
          if (/^#{1,6}\s/.test(first)) {
            const rest = g.lines.slice(1).join('\n');
            return (
              <div key={key}>
                <div className="font-semibold">{inline(first.replace(/^#{1,6}\s+/, ''))}</div>
                {rest ? <p className="whitespace-pre-wrap">{inline(rest)}</p> : null}
              </div>
            );
          }
          return (
            <p key={key} className="whitespace-pre-wrap">
              {inline(g.lines.join('\n'))}
            </p>
          );
        });
      })}
    </div>
  );
}
