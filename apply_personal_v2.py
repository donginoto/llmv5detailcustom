#!/usr/bin/env python3
"""Upgrade either NamelessKkang-style or existing donginoto personal translator.

No exact release/version or previous icon assumptions. Validate all changes in
memory before writing. Run in a GitHub Actions checkout; no Termux required.
"""
from pathlib import Path
import argparse
import json
import re
import sys

TAG = 'LLM_PERSONAL_V2_COMPAT_20261016'


def one(text, old, new, label):
    count = text.count(old)
    if count != 1:
        raise ValueError(f'{label}: expected one match, got {count}')
    return text.replace(old, new, 1)


def regex_one(text, pat, repl, label, flags=0):
    text, count = re.subn(pat, repl, text, count=1, flags=flags)
    if count != 1:
        raise ValueError(f'{label}: expected one regex match, got {count}')
    return text


HELPERS = r'''// LLM_PERSONAL_V2_COMPAT_20261016
// Keep the latest raw translation per message swipe, inside chat metadata.
function llmV2SwipeKey(message) {
    return String(Number.isInteger(message?.swipe_id) ? message.swipe_id : 0);
}

function llmV2Remember(message, originalText, translatedText) {
    if (typeof translatedText !== 'string' || !translatedText.trim()) return;
    message.extra ??= {};
    const saved = message.extra.llm_saved_translations_by_swipe ??= {};
    saved[llmV2SwipeKey(message)] = { originalText, translatedText };
    message.extra.llm_translation_text = translatedText;
    message.extra.original_text_for_translation = originalText;
}

function llmV2Saved(message, originalText) {
    const extra = message?.extra;
    if (!extra) return null;
    const bySwipe = extra.llm_saved_translations_by_swipe;
    const entry = bySwipe?.[llmV2SwipeKey(message)];
    if (typeof entry?.translatedText === 'string' && entry.translatedText.trim()) {
        return entry.translatedText;
    }
    // Legacy single-message storage is safe only if linked to this source.
    if (typeof extra.llm_translation_text === 'string' &&
        extra.original_text_for_translation === originalText) {
        return extra.llm_translation_text;
    }
    return null;
}

function llmV2Clear(message) {
    if (!message?.extra) return;
    if (message.extra.llm_saved_translations_by_swipe) {
        delete message.extra.llm_saved_translations_by_swipe[llmV2SwipeKey(message)];
    }
    delete message.extra.llm_translation_text;
}

// Update existing IndexedDB rows without deleting older translations first.
// A rejected transaction leaves the previous record intact.
async function llmV2Upsert(originalText, translatedText) {
    const db = await openDB();
    const record = {
        originalText,
        translation: translatedText,
        provider: extensionSettings.llm_provider,
        model: extensionSettings.llm_model,
        date: new Date(Date.now() + 9 * 60 * 60 * 1000).toISOString(),
    };
    return new Promise((resolve, reject) => {
        const tx = db.transaction(STORE_NAME, 'readwrite');
        const store = tx.objectStore(STORE_NAME);
        const cursorReq = store.index('originalText').openCursor(IDBKeyRange.only(originalText));
        let found = false;
        cursorReq.onsuccess = () => {
            const cursor = cursorReq.result;
            if (cursor) {
                if (!found) {
                    cursor.update({ ...record, id: cursor.primaryKey });
                    found = true;
                } else {
                    cursor.delete();
                }
                cursor.continue();
            } else if (!found) {
                store.add(record);
            }
        };
        cursorReq.onerror = () => tx.abort();
        tx.oncomplete = () => { db.close(); resolve(); };
        tx.onerror = () => { db.close(); reject(tx.error || new Error('IndexedDB update failed')); };
        tx.onabort = () => { db.close(); reject(tx.error || new Error('IndexedDB update aborted')); };
    });
}

async function llmV2Restore(messageId) {
    const context = getContext();
    const message = context.chat?.[messageId];
    if (!message) return;
    if (translationInProgress[messageId]) {
        toastr.info('번역이 진행 중입니다.');
        return;
    }
    const source = message.mes, swipe = message.swipe_id;
    const original = substituteParams(source, context.name1, message.name);
    const saved = llmV2Saved(message, original) ?? await getTranslationFromDB(original);
    if (getContext().chat !== context.chat || context.chat[messageId] !== message ||
        message.mes !== source || message.swipe_id !== swipe) return;
    if (typeof saved !== 'string' || !saved.trim()) {
        toastr.warning('저장된 번역이 없습니다.');
        return;
    }
    message.extra ??= {};
    message.extra.display_text = processTranslationText(original, saved);
    llmV2Remember(message, original, saved);
    delete message.extra.original_translation_backup;
    updateMessageBlock(messageId, message);
    emitTranslationUIUpdate(messageId, 'restore_saved_translation');
    $(`#chat .mes[mesid="${messageId}"] .mes_text`).data('showing-original', false);
    await context.saveChat();
    toastr.success(`저장된 번역을 복원했습니다 #${messageId}`);
}

// A native summary can be obstructed by message click handlers.
// Act only on author-provided details; do not interfere with LLM Translator's
// own folded original/translation UI.
function llmV2EnableDetailsClicks() {
    if (window.__llmV2DetailsClicks) return;
    window.__llmV2DetailsClicks = true;
    document.addEventListener('click', function(event) {
        const target = event.target instanceof Element ? event.target : null;
        const summary = target?.closest('summary');
        if (!summary || !summary.matches('#chat .mes_text details > summary')) return;
        const details = summary.parentElement;
        if (details.classList.contains('llm-translator-details')) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        details.open = !details.open;
    }, true);
}

'''

TRANSLATE_FUNCTION = r'''// The brain icon bypasses all caches; ordinary automatic renders do not.
async function translateMessage(messageId, forceTranslate = false, source = 'manual', { bypassCache = false } = {}) {
    const context = getContext();
    const message = context.chat?.[messageId];
    if (!message) return;
    message.extra ??= {};
    if (translationInProgress[messageId]) {
        if (source === 'manual' || bypassCache) toastr.info('번역이 이미 진행 중입니다.');
        return;
    }
    const sourceText = message.mes;
    const swipe = message.swipe_id;
    const stillCurrent = () => getContext().chat === context.chat &&
        context.chat[messageId] === message && message.mes === sourceText && message.swipe_id === swipe;
    translationInProgress[messageId] = true;
    try {
        const originalText = substituteParams(sourceText, context.name1, message.name);
        if (!originalText?.trim()) return;
        if (!bypassCache && !forceTranslate && message.extra.display_text) return;
        if (bypassCache || source === 'manual') {
            toastr.info(`${bypassCache ? '새 번역' : '번역'}을 시작합니다 #${messageId}`);
        }
        let translated = bypassCache ? null : llmV2Saved(message, originalText);
        if (!translated) translated = bypassCache ? null : await getTranslationFromDB(originalText);
        if (!stillCurrent()) return;
        if (!translated) {
            translated = await translate(originalText);
            if (typeof translated !== 'string' || !translated.trim()) {
                throw new Error('빈 번역 응답입니다. 기존 번역을 유지합니다.');
            }
            if (!stillCurrent()) return;
            await llmV2Upsert(originalText, translated);
        }
        if (!stillCurrent()) return;
        message.extra.display_text = processTranslationText(originalText, translated);
        llmV2Remember(message, originalText, translated);
        delete message.extra.original_translation_backup;
        updateMessageBlock(messageId, message);
        eventSource.emit('EXTENSION_LLM_TRANSLATE_DONE', {
            messageId, originalText, translatedText: message.extra.display_text,
            type: bypassCache ? 'retranslation' : 'translation',
        });
        emitTranslationUIUpdate(messageId, bypassCache ? 'retranslation' : 'translation');
        setTimeout(() => {
            $(`#chat .mes[mesid="${messageId}"] .mes_text`).data('showing-original', false);
        }, 100);
        await context.saveChat();
        if (bypassCache) toastr.success(`새 번역 완료 #${messageId}`);
    } catch (error) {
        console.error('[LLM Translator] Translation error:', error);
        toastr.error(`메시지 #${messageId}: ${error.message || '번역에 실패했습니다.'}`, '번역 실패', { timeOut: 10000 });
    } finally {
        translationInProgress[messageId] = false;
    }
}

'''

EDIT_FUNCTION = r'''// Preserve saved translations when a message's source text is edited.
async function handleMessageEdit(messageId) {
    const context = getContext();
    const message = context.chat?.[messageId];
    if (!message) return;
    message.extra ??= {};
    const saved = typeof translationsBeforeEdit !== 'undefined'
        ? translationsBeforeEdit.get(message) : undefined;
    if (typeof translationsBeforeEdit !== 'undefined') translationsBeforeEdit.delete(message);
    const source = message.mes, swipe = message.swipe_id;
    const original = substituteParams(source, context.name1, message.name);
    const previous = saved?.originalText ?? message.extra.original_text_for_translation;
    const backup = saved?.translationBackup ?? message.extra.original_translation_backup;
    const oldDisplay = saved?.displayText ?? message.extra.display_text;
    let raw = saved?.rawTranslation ?? llmV2Saved(message, previous);
    if (!raw && previous) {
        try { raw = await getTranslationFromDB(previous); }
        catch (error) { console.warn('[LLM Translator] Old cache not readable', error); }
    }
    if (!raw && oldDisplay && !backup && extensionSettings.translation_display_mode === 'disabled') {
        raw = oldDisplay;
    }
    if (getContext().chat !== context.chat || context.chat[messageId] !== message ||
        message.mes !== source || message.swipe_id !== swipe) return;
    if (!raw && !oldDisplay && !backup) return;
    if (raw) {
        if (previous !== original) {
            try { await llmV2Upsert(original, raw); }
            catch (error) { console.warn('[LLM Translator] Edit cache migration failed', error); }
        }
        llmV2Remember(message, original, raw);
    }
    const display = raw ? processTranslationText(original, raw) : (backup || oldDisplay);
    if (backup) {
        message.extra.original_translation_backup = display;
        message.extra.display_text = original;
    } else {
        message.extra.display_text = display;
        delete message.extra.original_translation_backup;
    }
    if (!raw && previous) message.extra.original_text_for_translation = previous;
    updateMessageBlock(messageId, message);
    $(`#chat .mes[mesid="${messageId}"] .mes_text`).data('showing-original', Boolean(backup));
    emitTranslationUIUpdate(messageId, 'source_edit');
    await context.saveChat();
}

'''


def splice_function(text, name, replacement, following, label):
    starts = list(re.finditer(r'\basync\s+function\s+' + re.escape(name) + r'\s*\(', text))
    if len(starts) != 1:
        raise ValueError(f'{label}: found {len(starts)} functions')
    st = starts[0].start()
    following_pos = text.find(following, starts[0].end())
    if following_pos == -1:
        raise ValueError(f'{label}: following function/comment not found')
    return text[:st] + replacement + text[following_pos:]


def patch_js(t):
    if TAG in t:
        print('Already contains personal.2 compatibility code; skipping index.js')
        return t
    required = ['async function translateMessage(', 'async function handleMessageEdit(',
                'const createTranslateButtons =', 'function initializeEventHandlers()',
                'function processTranslationText(', 'message.extra.display_text']
    missing = [k for k in required if k not in t]
    if missing:
        raise ValueError(f'Unsupported index.js structure: {missing}')

    # Insert helper by function name, not a version-dependent Korean comment.
    t = one(t, 'async function translateMessage(', HELPERS + 'async function translateMessage(', 'helpers insertion')
    t = splice_function(t, 'translateMessage', TRANSLATE_FUNCTION,
                        '// 원문과 번역문 토글', 'translateMessage')
    t = splice_function(t, 'handleMessageEdit', EDIT_FUNCTION,
                        '// 이벤트 핸들러 등록 함수', 'handleMessageEdit')

    # Optional cosmetic settings are anchored to the icon which both versions have.
    t = regex_one(t, r'(^\s*hide_legacy_translate_button\s*:\s*(?:true|false)\s*,)',
                  r'\1\n    hide_restore_translation_button: false,', 'settings default', re.M)
    t = regex_one(t, r'(^\s*\$\([\'\"]#hide_legacy_translate_button[\'\"]\)\.prop\(\'checked\',.*?\);)',
                  lambda m: m.group(1) + "\n    $('#hide_restore_translation_button').prop('checked', extensionSettings.hide_restore_translation_button);",
                  'settings hydrate', re.M)
    t = regex_one(t, r'(^\s*\$\(\'\.mes_legacy_translate\'\)\.toggle\([^\n]+;)',
                  lambda m: m.group(1) + "\n    $('.mes_restore_saved_translation').toggle(!extensionSettings.hide_restore_translation_button);",
                  'settings visibility', re.M)

    # Add independent restore icon, works whether personal retranslate icon exists.
    t = one(t, '    const legacyTranslateButton =', '''    const restoreSavedButton = $('<div>')
        .addClass('mes_button mes_restore_saved_translation fa-solid fa-clock-rotate-left interactable')
        .attr({ 'title': '마지막 저장 번역 복원 (API 호출 없음)',
            'aria-label': '저장된 번역 복원', 'role': 'button', 'tabindex': '0' });

    const legacyTranslateButton =''', 'restore icon create')
    t = one(t, '    extraMesButtons.prepend(legacyTranslateButton);', '''    if (extensionSettings.hide_restore_translation_button) restoreSavedButton.hide();
    extraMesButtons.prepend(restoreSavedButton);
    extraMesButtons.prepend(legacyTranslateButton);''', 'restore icon insert')
    t = one(t, "            'title': 'LLM 번역 (기존)',",
            "            'title': 'LLM 새 번역 (매번 API 호출)',", 'brain title')
    t = regex_one(t, r"translateMessage\(messageId,\s*true,\s*'manual'\s*\);",
                  "translateMessage(messageId, true, 'manual', { bypassCache: true });",
                  'brain bypass API')

    # The listener is registered in the same event chain for upstream / personal.
    marker = "        .on('click', '.mes .mes_llm_translate', function () {"
    t = one(t, marker, '''        .on('click', '.mes .mes_restore_saved_translation', function () {
            const id = $(this).closest('.mes').attr('mesid');
            llmV2Restore(id).catch(error => {
                console.error('[LLM Translator] restore failed', error);
                toastr.error('저장된 번역을 복원하지 못했습니다.');
            });
        })
''' + marker, 'restore handler')
    t = one(t, 'function initializeEventHandlers() {', '''function initializeEventHandlers() {
    llmV2EnableDetailsClicks();
    $('#hide_restore_translation_button').off('change.llmV2').on('change.llmV2', function() {
        extensionSettings.hide_restore_translation_button = $(this).is(':checked');
        saveSettingsDebounced();
        updateButtonVisibility();
    });''', 'enable click / checkbox')

    # retranslation (correction/paragraph) and translation editor also refresh snapshot.
    ret_start = t.find('async function retranslateMessage(')
    ret_end = t.find('async function translateMessage(', ret_start)
    if ret_start >= 0 and ret_end > ret_start:
        seg = t[ret_start:ret_end]
        if 'message.extra.display_text = processTranslationText(originalText, retranslation);' in seg:
            seg = one(seg, 'message.extra.display_text = processTranslationText(originalText, retranslation);',
                      'message.extra.display_text = processTranslationText(originalText, retranslation);\n        llmV2Remember(message, originalText, retranslation);', 'retranslation snapshot')
            t = t[:ret_start] + seg + t[ret_end:]

    if 'async function editTranslation(messageId)' in t:
        eds = t.index('async function editTranslation(messageId)')
        ede = t.find('\n// ', eds + 50)
        # Don't rely on next comment: modify the entire remaining text with unique anchors.
        t = regex_one(t,
            r'originalDbTranslation\s*=\s*(?:message\.extra\.llm_translation_text\s*\?\?\s*)?await getTranslationFromDB\(originalMessageText\);',
            'originalDbTranslation = llmV2Saved(message, originalMessageText) ?? await getTranslationFromDB(originalMessageText);',
            'editor restore source')
        t = one(t, 'message.extra.display_text = processedNewText;',
                'message.extra.display_text = processedNewText;\n                llmV2Remember(message, originalTextForDbKey, newText);',
                'editor snapshot')
        # Only the editor contains this exact form of delete.
        t = one(t, 'delete message.extra.display_text; // 명시적 삭제',
                'delete message.extra.display_text; // 명시적 삭제\n                llmV2Clear(message);',
                'editor delete snapshot')

    # Keep original author details intact rather than injecting per-line wrappers
    # around <details>, <summary>, and their contents. Works in every display mode.
    pattern = r'(function processTranslationText\(originalText, translatedText\)\s*\{)'
    t = regex_one(t, pattern,
        lambda m: m.group(1) + "\n    if (typeof translatedText === 'string' && /<details\\b/i.test(translatedText)) {\n"
        + "        return correctBackticks(translatedText);\n    }", 'authored details safety')

    return t


def patch_html(t):
    if 'id="hide_restore_translation_button"' in t:
        return t
    lines = t.splitlines(keepends=True)
    matches = [i for i, line in enumerate(lines) if 'id="hide_legacy_translate_button"' in line]
    if len(matches) != 1:
        raise ValueError(f'HTML settings anchor: expected 1, got {len(matches)}')
    i = matches[0]
    whitespace = re.match(r'\s*', lines[i]).group(0)
    lines.insert(i + 1, whitespace + '<input type="checkbox" id="hide_restore_translation_button">저장 번역 복원 아이콘 숨기기\n')
    return ''.join(lines)


def patch_manifest(t):
    data = json.loads(t)
    if not isinstance(data, dict) or data.get('js') != 'index.js':
        raise ValueError('Manifest is not the expected translation extension.')
    data['version'] = '1.3.5-custom-v5-personal.2'
    data['homePage'] = 'https://github.com/donginoto/llmv5personal'
    data['auto_update'] = False
    return json.dumps(data, indent=4, ensure_ascii=False) + '\n'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('repo_path', nargs='?', default='.')
    args = parser.parse_args()
    root = Path(args.repo_path)
    paths = ['index.js', 'index.html', 'manifest.json']
    # No files are written until all three transformations succeed.
    original = {name: (root / name).read_text(encoding='utf-8-sig') for name in paths}
    updated = dict(index_js=patch_js(original['index.js']),
                   index_html=patch_html(original['index.html']),
                   manifest=patch_manifest(original['manifest.json']))
    for name, value in zip(paths, updated.values()):
        (root / name).write_text(value, encoding='utf-8')
    print('Successfully updated:', ', '.join(paths))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('PATCH ERROR (extension files unchanged):', error, file=sys.stderr)
        sys.exit(1)
