# Выгрузка в Google Таблицу

Бот сам дописывает записи, заявки и заказы в Google Таблицу клиента. Ключи и сервисные аккаунты не нужны: в таблицу ставится небольшой скрипт, бот отправляет в него строки. Это бесплатно, данные остаются в аккаунте клиента.

Что попадает в таблицу:

| Бот | Лист | Когда |
| --- | --- | --- |
| booking | Записи | новая запись, перенос, отмена (статус обновляется в той же строке) |
| leads | Заявки | каждая заявка, все ответы анкеты по столбцам |
| shop | Заказы | новый заказ и каждая смена статуса |

Столбцы создаются сами по мере появления данных.

## Настройка (5 минут, делает клиент или мы с его доступом)

1. Создать Google Таблицу.
2. Меню **Расширения → Apps Script**, удалить всё в редакторе и вставить код ниже. Сохранить.
3. **Начать развертывание → Новое развертывание** → тип **Веб-приложение**. «Выполнять как»: **Я**, «Кто имеет доступ»: **Все**. Нажать «Развернуть» и разрешить доступ.
4. Скопировать URL веб-приложения (заканчивается на `/exec`) и вставить в `config.json` бота: `"sheet_webhook": "https://script.google.com/macros/s/.../exec"`. Либо передать переменной окружения `SHEET_WEBHOOK`.
5. Перезапустить бота.

Ссылка `/exec` — это ключ к записи в таблицу. Её не публикуют, но и вреда кроме лишних строк она нанести не может: читать таблицу по ней нельзя.

## Код скрипта

```javascript
function doPost(e) {
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const data = JSON.parse(e.postData.contents);
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const sheet = ss.getSheetByName(data.sheet) || ss.insertSheet(data.sheet);
    const row = data.row || {};

    // Шапка: добавляем недостающие столбцы.
    let header = sheet.getLastColumn() ? sheet.getRange(1, 1, 1, sheet.getLastColumn()).getValues()[0] : [];
    Object.keys(row).forEach(k => { if (header.indexOf(k) === -1) header.push(k); });
    sheet.getRange(1, 1, 1, header.length).setValues([header]).setFontWeight("bold");
    sheet.setFrozenRows(1);

    // Если строка с таким № уже есть — обновляем только присланные поля (смена статуса).
    const idCol = header.indexOf("№");
    let target = -1;
    if (idCol !== -1 && row["№"] !== undefined && sheet.getLastRow() > 1) {
      const ids = sheet.getRange(2, idCol + 1, sheet.getLastRow() - 1, 1).getValues();
      for (let i = 0; i < ids.length; i++) if (String(ids[i][0]) === String(row["№"])) { target = i + 2; break; }
    }
    if (target === -1) {
      sheet.appendRow(header.map(k => row[k] !== undefined ? row[k] : ""));
    } else {
      Object.keys(row).forEach(k => { if (k !== "Дата") sheet.getRange(target, header.indexOf(k) + 1).setValue(row[k]); });
    }
    return ContentService.createTextOutput(JSON.stringify({ ok: true })).setMimeType(ContentService.MimeType.JSON);
  } finally {
    lock.releaseLock();
  }
}
```
