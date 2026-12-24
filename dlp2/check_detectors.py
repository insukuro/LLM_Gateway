from app.detector.engine import detect_all, count_entities

examples = [
    "Напиши на user@example.com",
    "Звони +7 (999) 123-45-67",
    "Телефон 8 900 111 22 33",
    "Номер заказа 89991234567 не телефон",
    "Дата 12.05.2024 и счёт 40817810099910004312",
    "Смешанный: user@test.org и +7-900-123-45-67",
]

for text in examples:
    findings = detect_all(text)
    print("=" * 60)
    print("Текст:", text)
    print("Находки:")
    for f in findings:
        print(f"  {f.type:6} start={f.start:3} len={f.length:2} value={f.value!r}")
    print("entity_counts:", count_entities(findings))