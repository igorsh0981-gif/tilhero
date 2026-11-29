import type { RoleCode } from "@tilhero/contracts/admin";

/** The staff roles in the order of «Роли и доступ» and of the dev impersonation menu of the header (Shell.tsx). */
export const ROLE_CODES: readonly RoleCode[] = ["super_admin", "operations", "communications", "support", "methodist", "content_manager", "qa_analyst", "analyst", "auditor", "read_only"];
