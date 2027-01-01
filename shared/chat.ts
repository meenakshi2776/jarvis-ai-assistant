import type { Attachment, LiveEvent, Message, ToolExecution } from "./types"

/** What a conversation screen shows. Pure, so the web and mobile apps share and test it. */
export interface ChatState {
  conversationId: string | null
  messages: Message[]
  /** Answer being written. Null when nothing is in progress. */
  draft: { text: string; tools: ToolExecution[]; thinking: boolean; waiting?: number } | null
  error: string | null
}

export const emptyChat: ChatState = { conversationId: null, messages: [], draft: null, error: null }

export type ChatAction =
  | { type: "load"; id: string; messages: Message[] }
  | { type: "reset" }
  | { type: "send"; text: string; attachments?: Attachment[] }
  | { type: "tool"; tool: ToolExecution }
  | { type: "lost" }
  | LiveEvent

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case "reset":
      return emptyChat
    case "load":
      return { conversationId: action.id, messages: action.messages, draft: null, error: null }
    case "send":
      return {
        ...state,
        error: null,
        draft: { text: "", tools: [], thinking: true },
        messages: [...state.messages, {
          id: "sending", conversation_id: state.conversationId ?? "", role: "user", content: action.text,
          status: "complete", created_at: new Date().toISOString(), attachments: action.attachments ?? [], tools: [],
        }],
      }
    case "chat.started":
      if (!state.draft) return state
      return {
        ...state,
        conversationId: action.conversation_id,
        messages: state.messages.map((m) => (m.id === "sending" ? { ...action.message, tools: [] } : m)),
      }
    case "chat.delta":
      if (!state.draft) return state
      return { ...state, draft: { ...state.draft, text: state.draft.text + action.text, thinking: false, waiting: undefined } }
    case "chat.waiting":
      return state.draft ? { ...state, draft: { ...state.draft, thinking: true, waiting: action.seconds } } : state
    case "chat.tool": {
      if (!state.draft) return state
      const others = state.draft.tools.filter((t) => t.id !== action.tool.id)
      return { ...state, draft: { ...state.draft, tools: [...others, action.tool], thinking: true } }
    }
    case "chat.done":
      if (!state.draft) return state
      return { ...state, messages: [...state.messages, action.message], draft: null }
    case "chat.stopped":
    case "chat.error":
    case "lost": {
      if (!state.draft) return state
      const { text, tools } = state.draft
      const partial: Message[] = text || tools.length
        ? [{ id: `partial-${state.messages.length}`, conversation_id: state.conversationId ?? "", role: "assistant",
             content: text, status: "interrupted", created_at: new Date().toISOString(), attachments: [], tools }]
        : []
      const error = action.type === "chat.error" ? action.detail
        : action.type === "lost" ? "The connection dropped. Reopen the conversation to see the full answer." : null
      return { ...state, messages: [...state.messages, ...partial], draft: null, error }
    }
    case "tool":
      return {
        ...state,
        messages: state.messages.map((m) => ({
          ...m, tools: m.tools.map((t) => (t.id === action.tool.id ? action.tool : t)),
        })),
      }
    default:
      return state
  }
}

export const progressText = (draft: NonNullable<ChatState["draft"]>) =>
  draft.waiting ? `The AI service is busy. Continuing in about ${draft.waiting} seconds` : "Thinking"

/** Markdown reads badly aloud, so keep only the words. */
export function speakable(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?(```|$)/g, " (code is shown on screen) ")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/^\s*(#{1,6}|[-*+]|>)\s+/gm, "")
    .replace(/[*_`|]/g, "")
    .replace(/\s+/g, " ")
    .trim()
}
