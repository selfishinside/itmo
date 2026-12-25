# Источник данных

Road Surface Classification Dataset (RSCD), Tsinghua University. Исходная статья: A road surface image dataset with detailed annotations for driving assistance applications, https://pmc.ncbi.nlm.nih.gov/articles/PMC9343931/ .

Сайт авторов: https://thu-rsxd.com/rscd/ . Скачивание под CC BY-NC для некоммерческого использования: https://thu-rsxd.com/dxhdiefb/ .

В проекте использована подвыборка из публичного зеркала https://huggingface.co/datasets/rezzzq/RSCD-1million . Исходные пути для каждого файла сохранены в tables/split.csv, изображения обрезаны по центру и приведены к 192×192, сохранены в JPEG. Метки созданы на основе исходной разметки с объединением трёх типов неровности асфальта в dry/wet; fresh_snow соответствует snow. Данные предназначены для учебного некоммерческого применения.
