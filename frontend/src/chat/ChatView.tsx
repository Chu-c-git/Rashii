import { HttpAgent } from "@ag-ui/client";
import { CopilotKitProvider } from "@copilotkit/react-core/v2";
import { useMemo } from "react";
import DebugChat from "./DebugChat";
import { isDebugMode } from "./lib/debugMode";
import UserChat from "./UserChat";

/** 一般版只用總控一個 Agent，id 固定，不必先向後端取清單 */
const USER_AGENT_ID = "rashii";

function UserChatRoot() {
  const agents = useMemo(
    () => ({ [USER_AGENT_ID]: new HttpAgent({ url: `/api/agui/${USER_AGENT_ID}` }) }),
    [],
  );
  return (
    <CopilotKitProvider selfManagedAgents={agents} enableInspector={false}>
      <UserChat agentId={USER_AGENT_ID} />
    </CopilotKitProvider>
  );
}

/** 網址帶 ?debug 顯示開發除錯版，否則顯示一般使用者版 */
export default function ChatView() {
  return isDebugMode() ? <DebugChat /> : <UserChatRoot />;
}
