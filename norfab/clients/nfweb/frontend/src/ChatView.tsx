import { useEffect, useRef, useState } from "react";
import {
  AssistantRuntimeProvider,
  ComposerPrimitive,
  MessagePrimitive,
  ThreadPrimitive,
  useAuiState,
  useExternalStoreRuntime,
  type ThreadMessageLike,
} from "@assistant-ui/react";
import { MarkdownTextPrimitive, type CodeHeaderProps } from "@assistant-ui/react-markdown";
import {
  ActionIcon,
  Alert,
  Button,
  CopyButton,
  Group,
  Loader,
  Select,
  Stack,
  Text,
  Textarea,
} from "@mantine/core";
import {
  IconArrowDown,
  IconCheck,
  IconCopy,
  IconMessage,
  IconPlus,
  IconSend,
} from "@tabler/icons-react";
import remarkGfm from "remark-gfm";
import { webSocketUrl } from "./api";
import "./chat.css";

type ChatEvent =
  | { type: "ready"; profiles: string[] }
  | { type: "progress" | "answer" | "error"; text: string };

function CopyText({ value, label }: { value: string; label: string }) {
  return (
    <CopyButton value={value}>
      {({ copied, copy }) => (
        <ActionIcon
          variant="subtle"
          color={copied ? "green" : "gray"}
          onClick={copy}
          aria-label={copied ? "Copied" : label}
          title={copied ? "Copied" : label}
        >
          {copied ? <IconCheck size={16} /> : <IconCopy size={16} />}
        </ActionIcon>
      )}
    </CopyButton>
  );
}

const markdownComponents = {
  img: () => null,
  CodeHeader: ({ language, code }: CodeHeaderProps) => (
    <Group className="chat-code-header" justify="space-between">
      <Text size="xs" c="dimmed">
        {language || "Code"}
      </Text>
      <CopyText value={code} label="Copy code" />
    </Group>
  ),
};

function Markdown() {
  return (
    <MarkdownTextPrimitive
      className="chat-markdown"
      smooth={false}
      skipHtml
      remarkPlugins={[remarkGfm]}
      components={markdownComponents}
    />
  );
}

function ChatMessage() {
  const message = useAuiState((state) => state.message);
  const part = message.content[0];
  if (part?.type !== "text") return null;
  const failed = message.metadata.custom.error === true;
  const assistant = message.role === "assistant";
  return (
    <article className="chat-entry">
      <Group gap="xs" mb={4}>
        <Text size="sm" fw={700} c={failed ? "red" : assistant ? "orange" : "dimmed"}>
          {failed ? "Error" : assistant ? "Assistant" : "You"}
        </Text>
        {!failed && <CopyText value={part.text} label="Copy message" />}
      </Group>
      {assistant && !failed ? (
        <MessagePrimitive.Parts components={{ Text: Markdown }} />
      ) : (
        <Text size="sm" className="chat-plain">
          {part.text}
        </Text>
      )}
    </article>
  );
}

export default function ChatView({ active }: { active: boolean }) {
  const [session, setSession] = useState(0);
  const [profile, setProfile] = useState("");
  return (
    <section className="monitoring-dashboard chat-view" hidden={!active} aria-label="Agent chat">
      <ChatSession
        key={session}
        profile={profile}
        setProfile={setProfile}
        restart={() => setSession((id) => id + 1)}
      />
    </section>
  );
}

function ChatSession({
  profile,
  setProfile,
  restart,
}: {
  profile: string;
  setProfile: React.Dispatch<React.SetStateAction<string>>;
  restart: () => void;
}) {
  const [profiles, setProfiles] = useState<string[]>([]);
  const [entries, setEntries] = useState<ThreadMessageLike[]>([]);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const socket = useRef<WebSocket | null>(null);

  useEffect(() => {
    const ws = new WebSocket(webSocketUrl("/api/v1/ai/session"));
    socket.current = ws;
    ws.onmessage = (event) => {
      const data: ChatEvent = JSON.parse(event.data);
      if (data.type === "ready") {
        setProfiles(data.profiles);
        setProfile((previous) => (data.profiles.includes(previous) ? previous : data.profiles[0]));
      } else if (data.type === "progress") {
        setStatus(data.text);
      } else {
        setStatus("");
        setEntries((items) => [
          ...items,
          {
            role: "assistant",
            content: data.text,
            metadata: { custom: { error: data.type === "error" } },
          },
        ]);
      }
    };
    ws.onclose = (event) => {
      setStatus("");
      setError(
        event.reason ||
          "Connection lost. Any pending request may still finish. Start a new chat to reconnect.",
      );
    };
    return () => {
      ws.onmessage = ws.onclose = null;
      ws.close();
    };
  }, [setProfile]);

  const ready = profiles.length > 0 && !error;
  const runtime = useExternalStoreRuntime<ThreadMessageLike>({
    messages: entries,
    convertMessage: (message) => message,
    isRunning: !!status,
    isDisabled: !ready,
    onNew: async ({ content }) => {
      const part = content[0];
      if (part?.type !== "text" || !part.text.trim() || status) return;
      if (socket.current?.readyState !== WebSocket.OPEN) return;
      socket.current.send(JSON.stringify({ profile, text: part.text }));
      setEntries((items) => [...items, { role: "user", content: part.text }]);
      setStatus("Thinking…");
    },
  });

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <ThreadPrimitive.Root className="chat-thread">
        <Group justify="space-between" wrap="nowrap">
          <Select
            aria-label="Agent profile"
            placeholder="Agent profile"
            data={profiles}
            value={profile || null}
            allowDeselect={false}
            disabled={!ready || !!status}
            onChange={(value) => {
              if (value && value !== profile) {
                setProfile(value);
                restart();
              }
            }}
          />
          <Button
            variant="light"
            leftSection={<IconPlus size={16} />}
            disabled={!!status}
            onClick={restart}
          >
            New chat
          </Button>
        </Group>
        <ThreadPrimitive.Viewport className="chat-log" role="log" aria-label="Conversation">
          {!entries.length && !error && (
            <Stack align="center" gap="xs" className="chat-empty">
              {ready ? <IconMessage size={36} stroke={1.5} /> : <Loader size="sm" />}
              <Text fw={600} size="lg">
                {ready ? "Start a conversation" : "Connecting to NFWeb…"}
              </Text>
              {ready && (
                <Text size="sm" c="dimmed">
                  Your agent can use its configured tools and send data to its model provider.
                </Text>
              )}
            </Stack>
          )}
          <ThreadPrimitive.Messages>{() => <ChatMessage />}</ThreadPrimitive.Messages>
          {status && (
            <Group role="status" gap="xs">
              <Loader size="xs" />
              <Text size="sm">{status}</Text>
            </Group>
          )}
          {error && <Alert color="yellow">{error}</Alert>}
        </ThreadPrimitive.Viewport>
        <ThreadPrimitive.ScrollToBottom asChild>
          <ActionIcon className="chat-scroll" aria-label="Scroll to latest message" radius="xl">
            <IconArrowDown size={16} />
          </ActionIcon>
        </ThreadPrimitive.ScrollToBottom>
        <ComposerPrimitive.Root>
          <Group wrap="nowrap" align="end" gap="xs">
            <ComposerPrimitive.Input asChild cancelOnEscape={false} submitMode="enter">
              <Textarea
                flex={1}
                autosize
                minRows={2}
                maxRows={6}
                maxLength={16000}
                aria-label="Message"
                placeholder="Ask a question…"
                description="Enter to send · Shift+Enter for a new line"
              />
            </ComposerPrimitive.Input>
            <ComposerPrimitive.Send asChild>
              <Button leftSection={<IconSend size={16} />}>Send</Button>
            </ComposerPrimitive.Send>
          </Group>
        </ComposerPrimitive.Root>
      </ThreadPrimitive.Root>
    </AssistantRuntimeProvider>
  );
}
