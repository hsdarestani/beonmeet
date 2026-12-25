"""Upgrade exactly the audited common production overlay, never patch in place."""
from hashlib import sha256

BASE = "139a3f83e18ec3a1787d6d63d37c37d6d25e963f1ded0fdfc9a7477a332c48ad"
HOOK = r"""
        const ownedPage = this.page;
        let deadPage = false;
        let interruptLobby;
        const signalStage = async stage => {
            try {
                const response = await fetch(process.env.CONTROLLER_RECORDING_STARTED_URL, {
                    method: 'POST', signal: AbortSignal.timeout(4000),
                    headers: {'content-type':'application/json','x-beonmeet-secret':process.env.INTERNAL_SECRET},
                    body: JSON.stringify({userId,eventId:eventId || botId,stage})
                });
                if (!response.ok) throw Error('rejected');
            } catch { this._logger.warn('Recorder stage callback unavailable'); }
        };
        const interrupt = () => {
            if (deadPage) return;
            deadPage = true;
            if (interruptLobby) interruptLobby();
        };
        ownedPage.once('crash', interrupt);
        ownedPage.once('close', interrupt);
        try {
            await ownedPage.goto(url, {waitUntil:'domcontentloaded',timeout:30000});
        } catch (e) {
            await signalStage(deadPage ? 'browser_failure' : 'navigation_failure');
            throw e;
        }
        if (new URL(ownedPage.url()).hostname === 'accounts.google.com') {
            await signalStage('authentication_required');
            throw Error('Google authentication required');
        }
"""
WAIT = r"""
                let failure, waitTimeout, waitInterval;
                const waitingAtLobbySuccess = await new Promise(resolve => {
                    let finished = false, polling = false;
                    const started = Date.now();
                    const finish = (ok, reason) => {
                        if (finished) return;
                        finished = true;
                        failure = reason;
                        clearInterval(waitInterval);
                        clearTimeout(waitTimeout);
                        interruptLobby = undefined;
                        resolve(ok);
                    };
                    interruptLobby = () => finish(false, 'browser_failure');
                    waitTimeout = setTimeout(() => finish(false, 'admission_timeout'),
                        Math.min(300000, Math.max(30000, wanderingTime)));
                    waitInterval = setInterval(async () => {
                        if (deadPage || ownedPage.isClosed()) return interruptLobby?.();
                        if (!beOnMeetAdmissionNotified && Date.now()-started > 45000)
                            return finish(false, 'entry_unconfirmed');
                        if (polling) return;
                        polling = true;
                        try {
                            const result = await ownedPage.evaluate(expected => {
                                if (location.hostname === 'accounts.google.com') return 'authentication_required';
                                if (location.origin !== 'https://meet.google.com' || location.pathname !== expected)
                                    return 'navigation_failure';
                                const visible = el => el.getClientRects().length && getComputedStyle(el).visibility !== 'hidden';
                                const buttons = Array.from(document.querySelectorAll('button,[role=button]')).filter(visible)
                                    .map(el => String(el.getAttribute('aria-label') || el.innerText || '').toLowerCase());
                                const has = re => buttons.some(b => re.test(b));
                                const text = document.body.innerText.toLowerCase();
                                const leave = has(/leave call|anruf verlassen/);
                                const media = has(/microphone|mikrofon|camera|kamera/);
                                const people = buttons.some(b => /^(people|personen).*?\b([2-9]|[1-9]\d+)\b/.test(b));
                                const badge = Array.from(document.querySelectorAll('[data-avatar-count]')).some(
                                    e => visible(e) && Number(e.dataset.avatarCount) >= 1);
                                const controls = has(/raise hand|hand heben/) && has(/chat|nachrichten/);
                                if (/asking to join|request to join is pending|waiting for someone to let you in|someone in the (meeting|call) should let you in|you.ll join the call when|bitte warten sie|waiting for the host to join/.test(text))
                                    return 'pending';
                                if (/request to join was denied|you can.t join this (call|meeting)|denied your request|you.re not allowed to join|access denied/.test(text))
                                    return 'access_denied';
                                if (leave && media && (people || (badge && controls)) &&
                                    !has(/^(ask to join|join now|join anyway|teilnahme erbitten|jetzt teilnehmen)$/))
                                    return 'joined';
                                return 'unknown';
                            }, new URL(url).pathname);
                            if (finished) return;
                            if (result === 'joined') return finish(true);
                            if (result === 'pending') await notifyBeOnMeetWaitingForAdmission();
                            else if (result !== 'unknown') finish(false, result);
                        } catch { finish(false, 'browser_failure'); }
                        finally { polling = false; }
                    }, 1500);
                    if (deadPage) interruptLobby();
                });
                if (!waitingAtLobbySuccess) {
                    await signalStage(failure);
                    throw new error_1.WaitingAtLobbyRetryError(failure, '', false, 0);
                }
                await signalStage('joined');
                joinedMeeting = true;
                break;
"""

def patch(source):
    if sha256(source).hexdigest() != BASE:
        raise ValueError("Recorder version drift")
    lines = source.decode().splitlines(keepends=True)
    # Indexes are zero-based, tied to the exact SHA above.
    assert "waitAtLobbyPromise" in lines[354] and "if (!joinedMeeting)" in lines[592]
    # Remove the second independent admission algorithm and its ten-minute
    # timer. Only one observer may report lobby state and actual presence.
    lines[311:591] = [WAIT]
    lines[294] += "                        signal: AbortSignal.timeout(4000),\n"
    lines[179] = "            const maxJoinRequestAttempts = 1;\n"
    lines[108] = HOOK
    assert "if (hasGuestNameInput) {" in lines[225]
    lines[225] += """                await signalStage('entry_unconfirmed');
                throw new error_1.WaitingAtLobbyRetryError('Guest prejoin blocked', '', false, 0);
"""
    result = ''.join(lines).encode()
    verify_scope(result)
    return result


def verify_scope(result):
    marker = b"const evaluateCapture = recordingPage.evaluate("
    if result.count(marker) != 1:
        raise ValueError("Missing or ambiguous capture boundary")
    browser = result.split(marker)[1].split(b"await Promise.race([evaluateCapture")[0]
    if any(key in browser for key in (b"deadPage", b"signalStage", b"interruptLobby", b"ownedPage")):
        raise ValueError("Node lifecycle reference leaked into browser capture")
