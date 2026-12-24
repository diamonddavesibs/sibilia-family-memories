// Emails David when something is waiting for him on /admin.html.
// Sent through Resend (https://resend.com). If the key or sender is missing,
// or the send fails, the family member's request still goes through.

function addresses(s) {
  return String(s || "").split(",").map((x) => x.trim()).filter(Boolean);
}

async function sendNotice(env, subject, lines) {
  const to = addresses(env.NOTIFY_EMAILS || env.ADMIN_EMAILS);
  if (!env.RESEND_API_KEY || !env.NOTIFY_FROM || !to.length) {
    console.warn("Email alert skipped: RESEND_API_KEY, NOTIFY_FROM or a recipient is not set.");
    return;
  }
  try {
    const res = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: { authorization: `Bearer ${env.RESEND_API_KEY}`, "content-type": "application/json" },
      // Plain text only: names and notes are typed by strangers.
      body: JSON.stringify({ from: env.NOTIFY_FROM, to, subject, text: lines.join("\n") }),
    });
    if (!res.ok) console.error(`Email alert failed: ${res.status} ${await res.text()}`);
  } catch (e) {
    console.error("Email alert failed:", e);
  }
}

export function notifyRequest(env, origin, req) {
  return sendNotice(env, `${req.name} is asking to share photos on sibilia.us`, [
    `${req.name} (${req.email}) is asking for access to the family upload page.`,
    ...(req.relation ? [`Their note: ${req.relation}`] : []),
    "",
    `Approve or deny: ${origin}/admin.html`,
  ]);
}

export function notifyAlbum(env, origin, album) {
  const photos = album.photoCount === 1 ? "1 photo" : `${album.photoCount} photos`;
  const what = album.addTo ? `added ${photos} to "${album.label}"` : `sent a new album, "${album.label}" (${photos})`;
  return sendNotice(env, `${album.ownerName} ${what}`, [
    `${album.ownerName} (${album.owner}) ${what}.`,
    "",
    `Look it over: ${origin}/admin.html`,
  ]);
}
