"""Yapay zekâ ile sınıflandırma ve çeviri: Claude'dan şemaya uyan JSON yanıtı alır (proje adayları, alışveriş firmaları, çeviri).

Yalnız kullanıcı AI'yi açmış ve anahtar tanımlıysa çalışır. Çağıran modül ne gönderdiğini kendi belgesinde yazar: taramalarda
ileti gövdesi gitmez; çeviride (app/translate.py) yalnız kullanıcının çevirmek istediği ileti ya da dosya gider.
"""
import json
import logging

import anthropic

from . import config, security

log = logging.getLogger('mailmasters.aijson')


class AiError(Exception):
    """Kullanıcıya gösterilebilir Türkçe açıklama taşır."""


_ERRORS = (
    (anthropic.AuthenticationError, 'Anthropic API anahtarı geçersiz. AI ayarlarından anahtarı güncelleyin.'),
    (anthropic.PermissionDeniedError, 'API anahtarının bu modeli kullanma izni yok.'),
    (anthropic.RateLimitError, 'Claude şu anda yoğun ya da kullanım sınırına ulaşıldı.'),
    (anthropic.BadRequestError, 'Claude isteği kabul etmedi.'),
    (anthropic.APIStatusError, 'Claude hizmeti hata verdi.'),
    (anthropic.APIConnectionError, 'Claude hizmetine ulaşılamadı.'),
)


def key_if_enabled(con):
    """Kullanıcı AI'yi açmışsa API anahtarı, değilse None."""
    get = lambda k: (con.execute('SELECT value FROM settings WHERE key=?', (k,)).fetchone() or [None])[0]   # noqa: E731
    if get('ai_on') not in ('1', b'1'):
        return None
    blob = get('ai_key')
    return (security.unseal(blob) if blob is not None else config.AI_KEY) or None


def ask_json(api_key, system, user, schema, max_tokens=16000):
    """Tek model çağrısı; yanıt şemaya uyan bir sözlüktür. user: metin ya da içerik blokları. Testlerde yerine sahte işlev konur."""
    try:
        client = anthropic.Anthropic(api_key=api_key, max_retries=2)
        with client.messages.stream(
            model=config.AI_MODEL, max_tokens=max_tokens, system=system, messages=[{'role': 'user', 'content': user}],
            output_config={'effort': 'medium', 'format': {'type': 'json_schema', 'schema': schema}},
        ) as stream:
            msg = stream.get_final_message()
    except anthropic.APIError as e:
        log.warning('AI sınıflandırma hatası: %s', type(e).__name__)
        raise AiError(next((text for cls, text in _ERRORS if isinstance(e, cls)), 'Claude hizmeti hata verdi.')) from e
    if msg.stop_reason == 'refusal':
        raise AiError('Claude bu isteği yanıtlamadı.')
    if msg.stop_reason == 'max_tokens':
        raise AiError('Claude yanıtı tamamlayamadı (çok uzun).')
    text = ''.join(b.text for b in msg.content if b.type == 'text')
    try:
        out = json.loads(text)
    except ValueError as e:
        raise AiError('Claude beklenen biçimde yanıt vermedi.') from e
    if not isinstance(out, dict):
        raise AiError('Claude beklenen biçimde yanıt vermedi.')
    return out
