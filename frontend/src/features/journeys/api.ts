import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api/client';

export type SourceClass = 'PROVIDER_REPORTED' | 'OBSERVED' | 'MODEL_INFERRED';
export const SOURCE_CLASSES: SourceClass[] = ['PROVIDER_REPORTED', 'OBSERVED', 'MODEL_INFERRED'];
export const CLASS_LABEL: Record<SourceClass, string> = { PROVIDER_REPORTED: 'Engine-reported', OBSERVED: 'Observed', MODEL_INFERRED: 'Inferred' };
export type DemandClass = 'MEASURED' | 'ESTIMATED' | 'CUSTOMER_SUPPLIED' | 'NOT_MEASURED';
export const DEMAND_LABEL: Record<DemandClass, string> = { MEASURED: 'Measured', ESTIMATED: 'Estimated', CUSTOMER_SUPPLIED: 'Customer-supplied', NOT_MEASURED: 'Not measured' };

export interface Meta {
  source_classes: Record<SourceClass, string>;
  source_types: Record<string, { class: SourceClass; label: string }>;
  demand_classes: Record<DemandClass, string>;
  intents: Record<string, string>;
  opportunity_types: Record<string, string>;
  limits: { turns: number; engines: number; locations: number };
}
export interface FollowUp { intent_changed: boolean; from: string; to: string; narrows_by: string[] }
export interface TurnDef {
  turn_id: string; ordinal: number; prompt_text: string; parent_turn_id: string | null; intent: string; intent_label: string;
  intent_source: 'customer' | 'classified'; facets: Record<string, string>; named_entities: string[]; depth: number;
  topic_link: 'shared_topic' | 'implicit' | 'new_subject'; subject_terms: string[]; follow_up: FollowUp | null; children: string[];
}
export interface RunRow {
  run_id: string; engine_key: string; location_key: string; status: 'RUNNING' | 'COMPLETED' | 'PARTIAL' | 'FAILED';
  conversation_mode: 'CONTEXTUAL' | 'INDEPENDENT' | null; turns_ok: number; turns_failed: number; started_at: string; finished_at: string | null;
}
export interface Persistence {
  answered_turns: number; turns_mentioned: number; mention_rate: number | null; first_mention_turn: number | null;
  retained_after_first: number | null; dropped_at_turn: number | null; mentioned_in_last_turn: boolean | null;
}
export interface TimelineStep {
  result_id: string; turn_id: string; parent_turn_id: string | null; ordinal: number; prompt_text: string; status: string; error: string | null;
  conversation_mode: string | null; brand_mentioned: boolean | null; brand_position: number | null; brand_recommended: boolean | null;
  brand_cited: boolean | null; provider_queries: string[]; observed_at: string; excerpt: string;
  citations: { url: string; host: string; ownership: string }[];
  competitors_mentioned: { name: string; hostname: string; position: number | null }[];
  intent: string | null; facets: Record<string, string>; follow_up: FollowUp | null;
  brand_effect: 'kept' | 'gained' | 'lost' | 'still_absent' | null;
}
export interface Journey { run: RunRow; timeline: TimelineStep[]; brand: Persistence; competitors: ({ hostname: string; name: string } & Persistence)[] }
export interface Conversation {
  conversation_id: string; name: string; description: string; engines: string[]; locations: { country: string; city?: string; language?: string }[];
  status: string; source: string; created_at: string; topic: { topic: string | null; terms: string[] };
  turns: TurnDef[]; runs: RunRow[]; journeys: Journey[];
  history: { run_id: string; engine_key: string; location_key: string; started_at: string; status: string; conversation_mode: string | null; brand: Persistence }[];
  follow_ups: { turn_id: string; ordinal: number; prompt_text: string; follow_up: FollowUp | null; brand_effect: Record<string, number> }[];
  notes: { contextual: string; independent: string };
}
export interface ConversationSummary {
  conversation_id: string; name: string; description: string; engines: string[]; status: string; source: string;
  topic: { topic: string | null }; created_at: string; turns: number; last_run: RunRow | null; brand_mention_rate: number | null; journeys: number;
}
export interface Suggestion { topic: string | null; turns: { prompt_id: string; prompt_text: string; intent: string }[]; reason: string }
export interface Parent {
  parent_key: string; parent_text: string; prompt_id: string | null; origin: string; children: number;
  by_class: Partial<Record<SourceClass, number>>; engines_reporting: string[];
  collections: Record<string, { status: string; detail: string | null; collected_at: string }>;
}
export interface Signal { source: string; class: DemandClass | 'OBSERVED'; metric: string; value: number | null }
export interface Demand { demand_class: DemandClass; demand_value: number | null; demand_metric: string | null; signals: Signal[]; note: string | null }
export interface Visibility {
  status: 'MEASURED' | 'NOT_MEASURED'; answers: number; brand_mentions: number; brand_rate: number | null;
  competitors: { hostname: string; name: string; mentions: number; rate: number }[];
}
export interface Question {
  query_key: string; query_text: string; origin: string; prompt_id: string | null; source_classes: SourceClass[]; parents: string[];
  first_seen: string | null; is_parent: boolean; intent: string; facets: Record<string, string>; subject: string[];
  demand: Demand; visibility: Visibility; owned_page: { url: string; title: string | null; match: number } | null;
}
export interface Child {
  query_key: string; query_text: string; source_classes: SourceClass[]; primary_class: SourceClass;
  sources: { source_class: SourceClass; source_type: string; label: string; engine_key: string | null; times_seen: number; first_seen: string; last_seen: string }[];
  times_seen: number; first_seen: string; last_seen: string; intent: string; facets: Record<string, string>;
  demand: Demand; visibility: Visibility; owned_page: Question['owned_page'];
}
export interface Graph { parent: Question; children: Child[]; collections: Parent['collections']; market: { country: string } }
export interface Opportunity {
  key: string; type: string; label: string; question: string | null; query_key: string | null; detail: string; action: string; score: number;
  demand: Demand | null; visibility: Visibility | null; owned_page: Question['owned_page']; status: string; content_item_id: string | null;
  competitor?: { name: string; rate: number }; topic?: string; uncovered?: string[]; examples?: string[];
}
export interface Topic {
  topic: string; questions: number; demand: Partial<Record<'MEASURED' | 'ESTIMATED', { questions: number; total: number }>>;
  demand_classes: Partial<Record<DemandClass, number>>; source_classes: Partial<Record<SourceClass, number>>;
  visibility: { measured_questions: number; answers: number; brand_rate: number | null }; owned_coverage: number;
  intents: Record<string, number>; examples: string[]; open_opportunities: number;
}
export interface CompetitorFanout {
  rows: { query_text: string; query_key: string; is_parent: boolean; source_classes: SourceClass[]; visibility_status: string; answers: number;
    brand_rate: number | null; competitor_rates: Record<string, number | null>; dominated_by: string | null }[];
  competitors: { hostname: string; name: string; questions_present: number; questions_dominated: number }[];
  brand: { questions_present: number }; measured: number; unmeasured: number;
}

const KEY = 'journeys';
const base = (pid: string) => `/projects/${pid}/journeys`;
function useJ<T>(pid: string | undefined, path: string, query?: Record<string, string | number | undefined>, enabled = true) {
  return useQuery({ queryKey: [KEY, pid, path, query], queryFn: () => api.get<T>(`${base(pid!)}${path}`, query as Record<string, string>), enabled: Boolean(pid) && enabled });
}
export function useJMutation<B, R = unknown>(pid: string, method: 'post' | 'patch' | 'put' | 'delete', path: (b: B) => string, body?: (b: B) => unknown) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: B) => {
      const url = `${base(pid)}${path(b)}`;
      if (method === 'delete') return api.delete<R>(url);
      return api[method]<R>(url, body ? body(b) : b);
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: [KEY, pid] }),
  });
}

export const useMeta = (pid?: string) => useJ<Meta>(pid, '/meta');
export const useConversations = (pid?: string) => useJ<{ conversations: ConversationSummary[] }>(pid, '/conversations');
export const useConversation = (pid: string | undefined, id: string | null) => useJ<Conversation>(pid, `/conversations/${id}`, undefined, Boolean(id));
export const useSuggestions = (pid?: string) => useJ<{ suggestions: Suggestion[] }>(pid, '/conversations/suggestions');
export const useParents = (pid?: string) => useJ<{ parents: Parent[] }>(pid, '/fanout/parents');
export const useGraph = (pid: string | undefined, parent: string | null) => useJ<Graph>(pid, '/fanout/graph', { parent: parent ?? '' }, Boolean(parent));
export const useCompetitorFanout = (pid: string | undefined, parent: string | null) => useJ<CompetitorFanout>(pid, '/fanout/competitors', { parent: parent ?? '' }, Boolean(parent));
export const useDemand = (pid?: string) => useJ<{ questions: Question[]; by_class: Record<DemandClass, number>; classes: Record<DemandClass, string>; market: { country: string } }>(pid, '/demand');
export const useOpportunities = (pid?: string) => useJ<{ opportunities: Opportunity[]; by_type: Record<string, number>; pages: { status: string; reason?: string }; types: Record<string, string> }>(pid, '/opportunities');
export const useTopics = (pid?: string) => useJ<{ topics: Topic[]; pages: { status: string; reason?: string }; note: string }>(pid, '/topics');
