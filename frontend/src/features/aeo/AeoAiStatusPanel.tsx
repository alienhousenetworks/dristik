import { AiFailureReason, AiLegend, AiSourceBadge, groupReasons } from '@/components/trust/AiSource';
import type { DynamicSandboxEvaluation } from './aeoTypes';

/** Per-question badges: where the question and the answer came from, plus the exact AI failure reason. */
export function AeoAiProvenance({ ev }: { ev?: DynamicSandboxEvaluation | null }) {
  if (!ev) return null;
  const answerAi = ev.answer_source === 'ai_main_brain';
  const questionAi = ev.question_source === 'ai_main_brain';
  const legacy = !ev.answer_source && !ev.question_source;
  if (legacy) {
    return (
      <div className="flex flex-wrap gap-1.5">
        <AiSourceBadge kind="not_configured" label="AI source not recorded (audit run before tracking existed — re-run)" />
      </div>
    );
  }
  return (
    <div className="space-y-1.5">
      <div className="flex flex-wrap gap-1.5">
        <AiSourceBadge
          kind={questionAi ? 'ai' : 'deterministic'}
          label={questionAi ? 'Question: AI (main brain)' : 'Question: template'}
        />
        <AiSourceBadge
          kind={answerAi ? 'ai' : ev.ai_failure_reason ? 'ai_failed' : 'deterministic'}
          label={answerAi ? 'AI answer: main brain' : ev.ai_failure_reason ? 'AI answer: not produced' : 'Answer: deterministic'}
          title={ev.ai_provider ?? undefined}
        />
      </div>
      {!answerAi ? <AiFailureReason reason={ev.ai_failure_reason} /> : null}
      {!questionAi && ev.question_failure_reason ? (
        <AiFailureReason prefix="Why template question" reason={ev.question_failure_reason} />
      ) : null}
    </div>
  );
}

/**
 * Workspace-level summary: AEO uses the main-brain LLM router (LLM_PROVIDER), not the
 * GEO platform keys. Shows counts and the exact grouped failure reasons.
 */
export function AeoAiStatusPanel({ evaluations }: { evaluations?: DynamicSandboxEvaluation[] | null }) {
  const evs = evaluations ?? [];
  const total = evs.length;
  const tracked = evs.some((e) => e.answer_source || e.question_source);
  const aiAnswers = evs.filter((e) => e.answer_source === 'ai_main_brain').length;
  const aiQuestions = evs.filter((e) => e.question_source === 'ai_main_brain').length;
  const provider = evs.find((e) => e.ai_provider)?.ai_provider ?? null;
  const answerReasons = groupReasons(evs.filter((e) => e.answer_source !== 'ai_main_brain').map((e) => e.ai_failure_reason));
  const questionReasons = groupReasons(
    evs.filter((e) => e.question_source !== 'ai_main_brain').map((e) => e.question_failure_reason),
  );

  return (
    <section className="space-y-3 rounded-card border border-line-subtle bg-surface p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[14px] font-semibold text-ink-primary">What is AI and what is not</h3>
        <span className="font-mono text-[11px] text-ink-muted">
          Main brain: {provider ?? 'unknown (re-run audit to record)'}
        </span>
      </div>
      <AiLegend
        deterministic={
          <>
            Scores, question coverage, passage extractability, structure and the <b>crawled passage</b> shown under each
            question are computed by Python from your pages. No AI needed.
          </>
        }
        ai={
          <>
            Buyer-question generation and written answers use the <b>main brain</b> (your LLM_PROVIDER key). They do not
            use the GEO keys (ChatGPT, Gemini, Perplexity), so AEO AI works even without them.
          </>
        }
      />

      {total === 0 ? (
        <AiFailureReason
          prefix="No AI sandbox ran"
          reason="This audit has no AEO question sandbox (tier has 0 AEO questions, or the AEO pillar was not selected)."
        />
      ) : !tracked ? (
        <p className="text-[12px] text-ink-muted">
          This audit ran before AI tracking was added, so per-question AI source and failure reasons were not recorded. Re-run
          the audit to see them.
        </p>
      ) : (
        <>
          <div className="flex flex-wrap gap-2">
            <AiSourceBadge
              kind={aiQuestions === total ? 'ai' : aiQuestions === 0 ? 'ai_failed' : 'not_configured'}
              label={`Questions by AI: ${aiQuestions}/${total}`}
            />
            <AiSourceBadge
              kind={aiAnswers === total ? 'ai' : aiAnswers === 0 ? 'ai_failed' : 'not_configured'}
              label={`Answers by AI: ${aiAnswers}/${total}`}
            />
          </div>
          {questionReasons.length > 0 ? (
            <ul className="space-y-1">
              {questionReasons.slice(0, 3).map(([r, n]) => (
                <li key={r}>
                  <AiFailureReason prefix={`${n} template questions`} reason={r} />
                </li>
              ))}
            </ul>
          ) : null}
          {answerReasons.length > 0 ? (
            <ul className="space-y-1">
              {answerReasons.slice(0, 4).map(([r, n]) => (
                <li key={r}>
                  <AiFailureReason prefix={`${n} answers without AI`} reason={r} />
                </li>
              ))}
            </ul>
          ) : null}
        </>
      )}
    </section>
  );
}
