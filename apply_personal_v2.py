#!/usr/bin/env python3
"""Patch donginoto/llmv5personal v1.3.5-custom-v5-personal.1 to .2.

Works from a local checkout of this particular personal repo, not the upstream
NamelessKkang extension. Uses fail-fast anchors and keeps originals on errors.
"""
from pathlib import Path
import argparse
import sys


def once(text, old, new, label):
    n = text.count(old)
    if n != 1:
        raise ValueError(f'{label}: expected one source match, found {n}. No files were changed.')
    return text.replace(old, new, 1)


HELPERS = r'''// Personal v2: the latest saved translation belongs to the message's current swipe.
function llmCurrentSwipeKey(message) {
    return String(Number.isInteger(message?.swipe_id) ? message.swipe_id : 0);
}

function rememberTranslationForSwipe(message, originalText, translatedText) {
    if (typeof translatedText !== 'string' || !translatedText.trim()) return;
    message.extra ??= {};
    message.extra.llm_saved_translations_by_swipe ??= {};
    message.extra.llm_saved_translations_by_swipe[llmCurrentSwipeKey(message)] = {
        originalText,
        translatedText,
    };
}

function clearSavedTranslationForSwipe(message) {
    if (!message?.extra) return;
    if (message.extra.llm_saved_translations_by_swipe) {
        delete message.extra.llm_saved_translations_by_swipe[llmCurrentSwipeKey(message)];
    }
}

function getSavedTranslationForSwipe(message) {
    if (!message?.extra) return null;
    const snapshot = message.extra.llm_saved_translations_by_swipe?.[llmCurrentSwipeKey(message)];
    if (typeof snapshot?.translatedText === 'string' && snapshot.translatedText.trim()) {
        return snapshot.translatedText;
    }
    // Backward compatibility with the existing personal.1 format.
    const legacy = message.extra.llm_translation_text;
    return typeof legacy === 'string' && legacy.trim() ? legacy : null;
}

async function restoreLastSavedTranslation(messageId) {
    const context = getContext();
    const message = context.chat?.[messageId];
    if (!message) return;
    if (translationInProgress[messageId]) {
        toastr.info('번역 진행 중에는 저장된 번역을 복원할 수 없습니다.');
        return;
    }
    const original = substituteParams(message.mes, context.name1, message.name);
    const source = message.mes;
    const swipe = message.swipe_id;
    let saved = getSavedTranslationForSwipe(message);
    if (!saved) saved = await getTranslationFromDB(original);
    if (getContext().chat !== context.chat || context.chat[messageId] !== message ||
        message.mes !== source || message.swipe_id !== swipe) return;
    if (!saved) {
        toastr.warning('이 메시지에 저장된 번역이 없습니다.');
        return;
    }
    message.extra ??= {};
    message.extra.display_text = processTranslationText(original, saved);
    message.extra.llm_translation_text = saved;
    message.extra.original_text_for_translation = original;
    rememberTranslationForSwipe(message, original, saved);
    delete message.extra.original_translation_backup;
    await updateMessageBlock(messageId, message);
    emitTranslationUIUpdate(messageId, 'restore_saved_translation');
    $(`#chat .mes[mesid="${messageId}"] .mes_text`).data('showing-original', false);
    await context.saveChat();
    toastr.success(`저장된 번역을 불러왔습니다 #${messageId}`);
}

// Mask the complete HTML <details>...</details> tree as one block (including
// nested <details>) before line-by-line translation folding. Otherwise the
// extension may inject <summary> and <details> around each individual tag.
function maskBalancedHtmlDetails(text, source, map, counter) {
    const tags = /<\/?details\b[^>]*>/gi;
    let depth = 0;
    let start = -1;
    let cursor = 0;
    let output = '';
    let match;
    while ((match = tags.exec(text)) !== null) {
        if (!/^<\//.test(match[0])) {
            if (depth === 0) start = match.index;
            depth++;
        } else if (depth > 0) {
            depth--;
            if (depth === 0) {
                const token = `__MASK_NOFOLD_${source}_${counter++}__`;
                map[token] = text.slice(start, tags.lastIndex);
                output += text.slice(cursor, start) + `\n${token}\n`;
                cursor = tags.lastIndex;
                start = -1;
            }
        }
    }
    return { maskedText: output + text.slice(cursor), counter };
}

// Some chat click handlers intercept native <summary> interactions. Explicitly
// toggle authored details while leaving this extension's own folding alone.
function initializeAuthorDetailsClick() {
    if (window.__llmPersonalDetailsClickInstalled) return;
    window.__llmPersonalDetailsClickInstalled = true;
    document.addEventListener('click', function (event) {
        const target = event.target instanceof Element ? event.target : null;
        const summary = target?.closest('summary');
        if (!summary || !summary.matches('#chat .mes_text details > summary')) return;
        const details = summary.parentElement;
        if (details.classList.contains('llm-translator-details')) return;
        event.preventDefault();
        event.stopPropagation();
        details.open = !details.open;
    }, true);
}

'''


def patch_js(t):
    if 'restoreLastSavedTranslation(' in t:
        raise ValueError('Already patched; refusing to modify twice.')
    # Accept harmless changes to the personal.1 header or function signature.
    # Every real code modification below still requires exactly one matching
    # source anchor; a mismatch stops without altering any repository file.
    if 'async function translateMessage(' not in t:
        raise ValueError('index.js does not contain the expected translateMessage function.')
    t = once(t, '// 재번역 함수 (교정 또는 문단 맞추기)',
             HELPERS + '// 재번역 함수 (교정 또는 문단 맞추기)', 'helper insert')
    t = once(t, '    hide_retranslate_button: false,',
             '    hide_retranslate_button: false,\n    hide_restore_translation_button: false,', 'default')
    t = once(t,
             "    $('#hide_retranslate_button').prop('checked', extensionSettings.hide_retranslate_button);",
             "    $('#hide_retranslate_button').prop('checked', extensionSettings.hide_retranslate_button);\n    $('#hide_restore_translation_button').prop('checked', extensionSettings.hide_restore_translation_button);",
             'checkbox hydrate')
    t = once(t,
             "    $('.mes_llm_retranslate').toggle(!extensionSettings.hide_retranslate_button);",
             "    $('.mes_llm_retranslate').toggle(!extensionSettings.hide_retranslate_button);\n    $('.mes_restore_saved_translation').toggle(!extensionSettings.hide_restore_translation_button);",
             'visibility updater')
    t = once(t,
             "            'title': 'LLM 번역 (기존)',",
             "            'title': 'LLM 새 번역 (항상 API 호출)',",
             'brain title')
    t = once(t,
             "            'data-i18n': '[title]LLM 번역 (기존)',",
             "            'aria-label': 'LLM 새 번역',",
             'brain aria')
    t = once(t,
             "    const retranslateButton = $('<div>')",
             """    const restoreSavedButton = $('<div>')
        .addClass('mes_button mes_restore_saved_translation fa-solid fa-clock-rotate-left interactable')
        .attr({
            'title': '마지막 저장 번역 불러오기 (API 호출 없음)',
            'aria-label': '저장된 번역 불러오기',
            'role': 'button',
            'tabindex': '0'
        });

    const retranslateButton = $('<div>')""",
             'restore button creation')
    t = once(t,
             '    if (extensionSettings.hide_retranslate_button) {\n        retranslateButton.hide();\n    }',
             '    if (extensionSettings.hide_retranslate_button) {\n        retranslateButton.hide();\n    }\n    if (extensionSettings.hide_restore_translation_button) {\n        restoreSavedButton.hide();\n    }',
             'restore initial visibility')
    t = once(t,
             '    extraMesButtons.prepend(retranslateButton);',
             '    extraMesButtons.prepend(retranslateButton);\n    extraMesButtons.prepend(restoreSavedButton);',
             'restore icon insertion')
    t = once(t,
             "$('#hide_legacy_translate_button, #hide_retranslate_button, #hide_toggle_button,",
             "$('#hide_legacy_translate_button, #hide_retranslate_button, #hide_restore_translation_button, #hide_toggle_button,",
             'checkbox listener')
    t = once(t,
             "        translateMessage(messageId, true, 'manual');",
             "        translateMessage(messageId, true, 'manual', { bypassCache: true });",
             'brain calls fresh API')
    t = once(t,
             "        .on('click', '.mes .mes_llm_retranslate', function () {",
             """        .on('click', '.mes .mes_restore_saved_translation', function () {
            const messageId = $(this).closest('.mes').attr('mesid');
            restoreLastSavedTranslation(messageId).catch(error => {
                console.error('[LLM Translator] Restore failed:', error);
                toastr.error('저장된 번역을 불러오지 못했습니다.');
            });
        })
        .on('click', '.mes .mes_llm_retranslate', function () {""",
             'restore click handler')
    t = once(t,
             'function initializeEventHandlers() {',
             'function initializeEventHandlers() {\n    initializeAuthorDetailsClick();',
             'summary click install')
    # Prefer message-specific saved raw text, then shared cache.
    t = once(t,
             '            const cachedTranslation = bypassCache ? null : await getTranslationFromDB(originalText);',
             '            const cachedTranslation = bypassCache ? null : (getSavedTranslationForSwipe(message) ?? await getTranslationFromDB(originalText));',
             'message raw cache preference')
    t = once(t,
             '                message.extra.llm_translation_text = cachedTranslation;',
             '                message.extra.llm_translation_text = cachedTranslation;\n                rememberTranslationForSwipe(message, originalText, cachedTranslation);',
             'cache snapshot')
    t = once(t,
             '                message.extra.llm_translation_text = translation;',
             '                message.extra.llm_translation_text = translation;\n                rememberTranslationForSwipe(message, originalText, translation);',
             'fresh snapshot')
    t = once(t,
             '        message.extra.llm_translation_text = retranslation;',
             '        message.extra.llm_translation_text = retranslation;\n        rememberTranslationForSwipe(message, originalText, retranslation);',
             'retranslation snapshot')
    t = once(t,
             '                message.extra.llm_translation_text = newText;',
             '                message.extra.llm_translation_text = newText;\n                rememberTranslationForSwipe(message, originalTextForDbKey, newText);',
             'edited translation snapshot')
    t = once(t,
             '    if (rawTranslation != null) message.extra.llm_translation_text = rawTranslation;',
             '    if (rawTranslation != null) {\n        message.extra.llm_translation_text = rawTranslation;\n        rememberTranslationForSwipe(message, currentOriginalText, rawTranslation);\n    }',
             'persist after original edit')
    # Clearing translation must not leave an old snapshot revivable.
    t = once(t,
             '            delete mes.extra.llm_translation_text;',
             '            delete mes.extra.llm_translation_text;\n            delete mes.extra.llm_saved_translations_by_swipe;',
             'clear all snapshots')
    t = once(t,
             '                delete message.extra.llm_translation_text;\n                await updateMessageBlock(messageId, message);',
             '                delete message.extra.llm_translation_text;\n                clearSavedTranslationForSwipe(message);\n                await updateMessageBlock(messageId, message);',
             'delete in editor')
    t = once(t,
             '            delete message.extra.llm_translation_text;\n            await updateMessageBlock(messageId, message); // UI 업데이트',
             '            delete message.extra.llm_translation_text;\n            clearSavedTranslationForSwipe(message);\n            await updateMessageBlock(messageId, message); // UI 업데이트',
             'delete by message ID')
    # Do not clear per-swipe saved snapshots when swiping; remove only current visible raw.
    t = once(t,
             '    // 1. Combined(번역보호) -> 2. NoFold(접기보호) 순서로 처리',
             '    // Protect complete (also nested) <details> blocks before line segmentation.\n    const maskedDetails = maskBalancedHtmlDetails(currentText, source, map, maskCounter);\n    currentText = maskedDetails.maskedText;\n    maskCounter = maskedDetails.counter;\n\n    // 1. Combined(번역보호) -> 2. NoFold(접기보호) 순서로 처리',
             'balanced details masking')
    return t


def patch_html(t):
    return once(t,
        '<input type="checkbox" id="hide_retranslate_button">재번역 아이콘 숨기기',
        '<input type="checkbox" id="hide_retranslate_button">재번역 아이콘 숨기기\n'
        '                <input type="checkbox" id="hide_restore_translation_button">저장 번역 복원 아이콘 숨기기',
        'settings HTML')


def patch_manifest(t):
    t = once(t, '1.3.5-custom-v5-personal.1', '1.3.5-custom-v5-personal.2', 'manifest version')
    t = once(t, 'https://github.com/NamelessKkang/llm-translator-custom',
             'https://github.com/donginoto/llmv5personal', 'manifest homepage')
    return t


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('repo_path', nargs='?', default='.')
    args = parser.parse_args()
    path = Path(args.repo_path).expanduser().resolve()
    targets = {'index.js': patch_js, 'index.html': patch_html, 'manifest.json': patch_manifest}
    source, patched = {}, {}
    for name, modifier in targets.items():
        file = path / name
        source[name] = file.read_text(encoding='utf-8-sig')
        source[name] = source[name].replace('\r\n', '\n')
        patched[name] = modifier(source[name])
    # Atomic-ish write with rollback for an I/O error.
    for name in targets:
        (path / (name + '.before-personal-v2.bak')).write_text(source[name], encoding='utf-8')
    try:
        for name in targets:
            (path / name).write_text(patched[name], encoding='utf-8')
    except Exception:
        for name in targets:
            (path / name).write_text(source[name], encoding='utf-8')
        raise
    print('Applied llmv5personal .2 to index.js, index.html, manifest.json')
    print('Backups: *.before-personal-v2.bak (not included in git commit)')

if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'ERROR (no changes unless I/O error): {exc}', file=sys.stderr)
        sys.exit(1)
