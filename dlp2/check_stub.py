from app.detector.stub import decide_verdict

examples = [
    # allow
    [
        {"id": "f1", "text": "Подготовь структуру отчёта за месяц"}
    ],
    # mask
    [
        {"id": "f1", "text": "Отправь письмо на user@example.com"},
        {"id": "f2", "text": "И копию на admin@test.org"}
    ],
    # block
    [
        {"id": "f1", "text": "Заключи договор с ООО Рогатые Копыта"}
    ],
]

for i, fragments in enumerate(examples, 1):
    result = decide_verdict(fragments)
    print("=" * 60)
    print(f"Пример {i}")
    print("Входные fragments:", fragments)
    print("Вердикт:", result["verdict"])
    print("Результат fragments:", result["fragments"])
    print("incident:", result["incident"])
    print()