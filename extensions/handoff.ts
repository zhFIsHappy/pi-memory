/**
 * /handoff [what comes next]: the current session writes its handoff note with the handoff skill,
 * then a new session linked to this one starts from that note. The note is found by session id,
 * so sessions running in parallel cannot get each other's notes.
 */
import { realpathSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const MEM = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "bin", "mem");

export default function (pi: ExtensionAPI) {
	/** The notes of one session, newest first, with the time each was last written. */
	async function notesOf(session: string): Promise<Map<string, number>> {
		const done = await pi.exec(MEM, ["notes", "--session", session]);
		if (done.code !== 0) throw new Error(done.stderr.trim() || "mem notes failed");
		const paths = done.stdout.split("\n").filter(Boolean);
		return new Map(paths.map((path) => [path, statSync(path).mtimeMs]));
	}

	pi.registerCommand("handoff", {
		description: "Save a handoff note and continue from it in a new session",
		handler: async (args, ctx) => {
			if (!ctx.hasUI) return;
			const parentSession = ctx.sessionManager.getSessionFile();
			const id = ctx.sessionManager.getSessionId();
			if (!parentSession) {
				ctx.ui.notify("This session is not saved, so it cannot be handed off", "error");
				return;
			}
			try {
				await ctx.waitForIdle();
				const before = await notesOf(id);
				pi.sendUserMessage(`/skill:handoff ${args}`.trim(), { expandPromptTemplates: true });
				// The message starts its run a moment later; only then is there something to wait for.
				for (let i = 0; i < 50 && ctx.isIdle(); i++) await new Promise((r) => setTimeout(r, 100));
				await ctx.waitForIdle();

				const written = [...(await notesOf(id))].filter(([path, time]) => before.get(path) !== time);
				if (!written.length) {
					ctx.ui.notify(`No handoff note with session_id ${id} was saved, so no new session was started`, "error");
					return;
				}
				const note = written.sort((a, b) => b[1] - a[1])[0][0];
				await ctx.newSession({
					parentSession,
					withSession: (next) =>
						next.sendUserMessage(
							[
								`Read the handoff note "${note}".`,
								"Then run `mem notes` and read the wiki pages it lists that are about this task; where they disagree, the newer statement counts.",
								"The note can be wrong or out of date: before you rely on a statement in it, check that it is still true and applies to this task.",
								`If a detail is missing, search the session it came from; it is long, so do not read it whole: "${parentSession}".`,
								"Then do what the note's resume prompt says.",
							].join("\n"),
						),
				});
			} catch (e) {
				ctx.ui.notify(`Handoff failed: ${e instanceof Error ? e.message : e}`, "error");
			}
		},
	});
}
