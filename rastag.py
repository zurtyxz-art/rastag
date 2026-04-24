import os
import logging
from datetime import datetime
from pathlib import Path

from aiogram import Bot, Dispatcher, types
from aiogram.types import InputFile
from aiogram.filters import Command
import cv2
from PIL import Image
import numpy as np

API_TOKEN = '8604412579:AAHHibK_DSWa1IWj_cMt0yxb5Xj8y41KcDo'

logging.basicConfig(level=logging.INFO)

bot = Bot(token=API_TOKEN)
dp = Dispatcher()

TEMP_DIR = Path('temp')
TEMP_DIR.mkdir(exist_ok=True)

MAX_FILE_SIZE_MB = 300
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024

user_processing = set()

ASPECT_RATIOS = {
    '1:1': (1, 1),
    '4:5': (4, 5),
    '9:16': (9, 16),
    '16:9': (16, 9),
    '2:3': (2, 3),
    '3:4': (3, 4)
}


def get_target_size(current_width, current_height, target_ratio):
    current_ratio = current_width / current_height
    target_width_ratio, target_height_ratio = target_ratio
    target_ratio_value = target_width_ratio / target_height_ratio

    if current_ratio > target_ratio_value:
        new_width = current_width
        new_height = int(current_width / target_ratio_value)
    else:
        new_height = current_height
        new_width = int(current_height * target_ratio_value)

    return new_width, new_height


def resize_image(image_path, output_path, target_ratio):
    img = Image.open(image_path)
    original_width, original_height = img.size

    new_width, new_height = get_target_size(original_width, original_height, target_ratio)

    img_resized = img.resize((new_width, new_height), Image.LANCZOS)

    top = (new_height - original_height) // 2
    left = (new_width - original_width) // 2

    if target_ratio[0] > target_ratio[1]:
        final_height = original_height
        final_width = int(original_height * target_ratio[0] / target_ratio[1])
        left = (new_width - final_width) // 2
        img_cropped = img_resized.crop((left, 0, left + final_width, final_height))
    else:
        final_width = original_width
        final_height = int(original_width * target_ratio[1] / target_ratio[0])
        top = (new_height - final_height) // 2
        img_cropped = img_resized.crop((0, top, final_width, top + final_height))

    img_cropped.save(output_path, quality=95, optimize=True)
    return output_path


def resize_video(video_path, output_path, target_ratio):
    cap = cv2.VideoCapture(str(video_path))
    fps = int(cap.get(cv2.CAP_PROP_FPS))
    original_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    original_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    target_width, target_height = get_target_size(original_width, original_height, target_ratio)

    if target_ratio[0] > target_ratio[1]:
        final_width = target_width if target_width <= target_height else target_height
        final_height = int(final_width * target_ratio[1] / target_ratio[0])
    else:
        final_height = target_height if target_height <= target_width else target_width
        final_width = int(final_height * target_ratio[0] / target_ratio[1])

    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    out = cv2.VideoWriter(str(output_path), fourcc, fps, (final_width, final_height))

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        resized_frame = cv2.resize(frame, (target_width, target_height), interpolation=cv2.INTER_LANCZOS4)

        start_x = (target_width - final_width) // 2
        start_y = (target_height - final_height) // 2
        cropped_frame = resized_frame[start_y:start_y + final_height, start_x:start_x + final_width]

        out.write(cropped_frame)

    cap.release()
    out.release()
    return output_path


@dp.message(Command('start'))
async def start_command(message: types.Message):
    await message.answer('Отправьте фото или видео для изменения формата\nМаксимальный размер файла: 300 MB')


@dp.message(Command('help'))
async def help_command(message: types.Message):
    await message.answer(
        'Отправьте медиафайл, после чего выберите нужный формат\nОграничения: 1 файл за раз, до 300 MB')


@dp.message(lambda message: message.photo or message.video)
async def handle_media(message: types.Message):
    user_id = message.from_user.id

    if user_id in user_processing:
        await message.answer('Подождите, ваш предыдущий файл еще обрабатывается')
        return

    file_size = 0
    file_type = None
    file_id = None

    if message.photo:
        file_id = message.photo[-1].file_id
        file_type = 'photo'
        file_info = await bot.get_file(file_id)
        file_size = file_info.file_size
    elif message.video:
        file_id = message.video.file_id
        file_type = 'video'
        file_size = message.video.file_size

    if file_size > MAX_FILE_SIZE_BYTES:
        await message.answer(f'Файл слишком большой. Максимальный размер: {MAX_FILE_SIZE_MB} MB')
        return

    user_processing.add(user_id)

    temp_file_path = TEMP_DIR / f'{user_id}_{datetime.now().timestamp()}'

    if file_type == 'photo':
        temp_file_path = temp_file_path.with_suffix('.jpg')
    else:
        temp_file_path = temp_file_path.with_suffix('.mp4')

    try:
        file = await bot.get_file(file_id)
        await bot.download_file(file.file_path, temp_file_path)

        user_data = {
            'file_path': temp_file_path,
            'file_type': file_type
        }

        keyboard = types.InlineKeyboardMarkup(inline_keyboard=[
            [types.InlineKeyboardButton(text=ratio, callback_data=f'{ratio}_{user_id}_{file_type}')]
            for ratio in ASPECT_RATIOS.keys()
        ])

        await message.answer('Выберите формат:', reply_markup=keyboard)
    except Exception as e:
        await message.answer(f'Ошибка при загрузке файла: {str(e)}')
        user_processing.discard(user_id)
        if temp_file_path.exists():
            os.remove(temp_file_path)


@dp.callback_query(lambda call: any(ratio in call.data for ratio in ASPECT_RATIOS.keys()))
async def process_ratio_selection(callback: types.CallbackQuery):
    data_parts = callback.data.split('_')
    ratio_name = data_parts[0]
    user_id = int(data_parts[1])
    file_type = data_parts[2]

    if user_id not in user_processing:
        await callback.message.answer('Сессия истекла. Отправьте файл заново')
        await callback.answer()
        return

    existing_files = list(TEMP_DIR.glob(f'{user_id}_*.{"jpg" if file_type == "photo" else "mp4"}'))

    if not existing_files:
        await callback.message.answer('Файл не найден. Отправьте файл заново')
        user_processing.discard(user_id)
        await callback.answer()
        return

    original_file = existing_files[0]
    output_path = TEMP_DIR / f'output_{user_id}_{datetime.now().timestamp()}.{"jpg" if file_type == "photo" else "mp4"}'

    target_ratio = ASPECT_RATIOS[ratio_name]

    await callback.message.edit_text('Обработка файла...')

    try:
        if file_type == 'photo':
            resize_image(original_file, output_path, target_ratio)
            with open(output_path, 'rb') as img_file:
                await bot.send_photo(callback.message.chat.id, InputFile(img_file, filename='result.jpg'))
        else:
            resize_video(original_file, output_path, target_ratio)
            with open(output_path, 'rb') as video_file:
                await bot.send_video(callback.message.chat.id, InputFile(video_file, filename='result.mp4'))

        await callback.message.delete()
        await callback.message.answer('Готово!')

        os.remove(original_file)
        os.remove(output_path)

    except Exception as e:
        await callback.message.edit_text(f'Ошибка: {str(e)}')

    user_processing.discard(user_id)
    await callback.answer()


async def cleanup_old_files():
    import asyncio
    from datetime import timedelta

    while True:
        await asyncio.sleep(3600)
        for file in TEMP_DIR.glob('*'):
            if datetime.now() - datetime.fromtimestamp(file.stat().st_ctime) > timedelta(hours=1):
                try:
                    os.remove(file)
                except:
                    pass


async def main():
    import asyncio
    asyncio.create_task(cleanup_old_files())
    await dp.start_polling(bot)


if __name__ == '__main__':
    import asyncio

    asyncio.run(main())