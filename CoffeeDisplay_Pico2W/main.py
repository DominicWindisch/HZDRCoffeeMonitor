import bluetooth
import network
import epd_v2
import struct
import time
import framebuf
import sprites
import gc
from hzdr_logo import logo_data, logo_width, logo_height

from writer import Writer
import font_clock
import font_text

# Kurze Pause zum Einschwingen der Spannung bei Netzteilen
time.sleep(2.0)

print("=== Coffee Monitor: Modern Tile Dashboard ===")

# --- BLE SCANNER SETUP ---
ble = bluetooth.BLE()
print("> wake up radio chip via WLAN")
wlan = network.WLAN(network.STA_IF)
wlan.active(True)
time.sleep(0.5)
print("> activate BLE")
ble.active(True)

epd = epd_v2.EPD_7in5()

is_sleeping = False

# --- BLUETOOTH IRQ ---
new_ble_data = None
ble_update_flag = False

def bt_irq(event, data):
    global new_ble_data, ble_update_flag
    if event == 5: # _IRQ_SCAN_RESULT
        _, _, _, _, adv_data = data
        
        i = 0
        found_data = None
        adv_len = len(adv_data)
        while i + 1 < adv_len:
            length = adv_data[i]
            if length == 0 or (i + 1 + length) > adv_len:
                break
            type = adv_data[i+1]
            if type == 0xFF: # Manufacturer Specific Data
                found_data = adv_data[i+2 : i+1+length]
                break
            i += 1 + length
            
        if found_data and len(found_data) >= 17 and found_data[0:2] == b'\xfe\xca':
            new_ble_data = bytes(found_data[2:17])
            ble_update_flag = True

ble.irq(bt_irq)
print("> activate gap_scan")
ble.gap_scan(0, 30000, 30000)

# --- ZEICHEN-FUNKTIONEN ---
class DisplayProxy(framebuf.FrameBuffer):
    def __init__(self, fb_data, w, h, fmt):
        super().__init__(fb_data, w, h, fmt)
        self.width = w
        self.height = h
    
display_proxy = DisplayProxy(epd.imageblack, 800, 480, framebuf.MONO_HLSB)
clock_writer = Writer(display_proxy, font_clock)
text_writer = Writer(display_proxy, font_text)

logo_fb = framebuf.FrameBuffer(
    logo_data, 
    logo_width, 
    logo_height, 
    framebuf.MONO_HLSB
)

def dither_rect(x, y, w, h):
    for py in range(y, y + h):
        start_x = x if py % 2 == 0 else x + 1
        for px in range(start_x, x + w, 2):
            display_proxy.pixel(px, py, 0x00)

def dither_erase_rect(x, y, w, h):
    for py in range(y, y + h):
        start_x = x if py % 2 == 0 else x + 1
        for px in range(start_x, x + w, 2):
            display_proxy.pixel(px, py, 0xff)

def draw_icon_battery_low(x, y):
    for i in range(3):
        display_proxy.rect(x + i, y + i, 28 - 2*i, 16 - 2*i, 0x00)
    display_proxy.fill_rect(x + 28, y + 4, 3, 8, 0x00)
    display_proxy.fill_rect(x + 4, y + 4, 5, 8, 0x00)

def draw_tile(tile_x, tile_y, pot):
    w, h = 175, 290 
    
    if pot['conn'] == 0: 
        dither_rect(tile_x + 10, tile_y + 10, w, h)
        
    display_proxy.fill_rect(tile_x, tile_y, w, h, 0xff) 
    display_proxy.rect(tile_x, tile_y, w, h, 0x00)

    if pot['is_brewing'] == 1 and pot['conn'] == 0:
        for i in range(5):
            display_proxy.rect(tile_x + i, tile_y + i, w - 2*i, h - 2*i, 0x00)

    carafe_x = tile_x + 20
    carafe_y = tile_y + 20
    if pot['conn'] == 1:
        fb_nowifi = framebuf.FrameBuffer(bytearray(sprites.no_wifi), 135, 162, framebuf.MONO_HLSB)
        display_proxy.blit(fb_nowifi, carafe_x, carafe_y)
    else:
        if pot['is_brewing'] == 1:
            category = 'kocht'
        elif pot['fill'] > 0:
            if pot['steam_level'] == 0:
                category = 'kalt'
            elif pot['steam_level'] == 1:
                category = 'steam1'
            elif pot['steam_level'] == 2:
                category = 'steam2'
            elif pot['steam_level'] == 3:
                category = 'steam3'
            else:
                category = 'fill'
        else:
            category = 'fill'
            
        sprite_data = sprites.sheet[category][pot['fill']]
        fb_sprite = framebuf.FrameBuffer(bytearray(sprite_data), 135, 162, framebuf.MONO_HLSB)
        display_proxy.blit(fb_sprite, carafe_x, carafe_y)
    
    display_proxy.hline(tile_x + 10, tile_y + 215, w - 20, 0x00)
    display_proxy.fill_rect(tile_x + 5, tile_y + 225, w - 10, 55, 0xff)
    
    Writer.set_textpos(display_proxy, tile_y + 240, tile_x + 20)
    
    if pot['conn'] == 1:
        text_writer.printstring("Offline")
    elif pot['fill'] == 0:
        text_writer.printstring("Leer")
    elif pot['is_brewing'] == 1:
        text_writer.printstring("Kocht...")
    else:
        if pot['age_mins'] == 0:
            text_writer.printstring("Gerade eben")
        elif pot['age_mins'] < 60:
            text_writer.printstring(f"Vor {pot['age_mins']} Min.")
        elif pot['age_mins'] < 120:
            text_writer.printstring("Vor > 1h")
        elif pot['age_mins'] < 180:
            text_writer.printstring("Vor > 2h")
        elif pot['age_mins'] < 240:
            text_writer.printstring("Vor > 3h")
        else:
            text_writer.printstring("Vor > 4h")
    
    badge_x = tile_x + 130
    badge_y = tile_y + 240
    
    if pot['batt'] == 1:
        draw_icon_battery_low(badge_x, badge_y - 22) 

    if pot['conn'] == 1:
        for py in range(tile_y , tile_y + h ):
            start_x = tile_x if py % 2 == 0 else tile_x + 1
            for px in range(start_x, tile_x + w , 2):
                display_proxy.pixel(px, py, 0xff)

def update_display(coffee_pots):
    for i, pot in enumerate(coffee_pots):
        x = 15 + i * 195
        draw_tile(x, 130, pot)

def draw_footer(last_update_text):
    display_proxy.fill_rect(0, 455, 800, 35, 0xff) 
    Writer.set_textpos(display_proxy, 455, 25)
    text_writer.printstring(f"Aktualisiert: {last_update_text}")
    
    dot_x_small = 312
    display_proxy.fill_rect(dot_x_small, 461, 3, 3, 0x00)
    display_proxy.fill_rect(dot_x_small, 469, 3, 3, 0x00)
    dither_erase_rect(25, 455, 775, 35)

def draw_header(time_str_spaced, date_str):
    display_proxy.fill_rect(0, 0, 800, 110, 0xff) 
    display_proxy.blit(logo_fb, 20, 20)
    
    Writer.set_textpos(display_proxy, 15, 580)
    clock_writer.printstring(time_str_spaced)
    
    dot_x = 676
    display_proxy.fill_rect(dot_x, 30, 10, 10, 0x00)
    display_proxy.fill_rect(dot_x, 50, 10, 10, 0x00)
    
    Writer.set_textpos(display_proxy, 80, 660)
    text_writer.printstring(date_str)
    
    display_proxy.hline(0, 110, 800, 0x00)

print("> var init")
current_hour = 12
current_min = 0
current_day = 1
current_month = 1
current_year = 2026

coffee_pots_data = [{'fill': 0, 'batt': 0, 'conn': 1, 'is_brewing': 0, 'steam_level': 0, 'age_mins': 0} for _ in range(4)]

last_ble_rx_ms = time.ticks_ms()
last_minute_tick = time.ticks_ms()
last_update_time = "Niemals"
last_full_refresh = -1
needs_display_update = False
last_processed_payload = b''

print("> var init complete")

# --- REFRESH LOGIK ---
def get_dirty_rect(old, new, width, height):
    """Bounding box of changed pixels, aligned to byte columns."""
    stride = width // 8
    xmin = stride
    xmax = -1
    ymin = height
    ymax = -1
    for y in range(height):
        off = y * stride
        row_min = stride
        row_max = -1
        for xb in range(stride):
            if old[off + xb] != new[off + xb]:
                if row_min == stride:
                    row_min = xb
                row_max = xb
        if row_max >= 0:
            if y < ymin:
                ymin = y
            ymax = y
            if row_min < xmin:
                xmin = row_min
            if row_max > xmax:
                xmax = row_max
    if ymax < 0:
        return None
    return (xmin * 8, ymin, (xmax - xmin + 1) * 8, ymax - ymin + 1)


def do_full_refresh():
    global last_full_refresh
    last_full_refresh = current_min
    print("=> Starte FULL REFRESH...")
    epd.init()
    display_proxy.fill(0xff)

    time_str = f"{current_hour:02d} {current_min:02d}"
    date_str = f"{current_day:02d}.{current_month:02d}.{current_year}"
    draw_header(time_str, date_str)
    update_display(coffee_pots_data)
    draw_footer(last_update_time)
    
    epd.display()
    epd.init_part()
    gc.collect()
    print("Full Refresh abgeschlossen.")

def do_partial_refresh():
    rect = get_dirty_rect(epd.buffer_old, epd.buffer_black, epd.width, epd.height)
    if rect is None:
        print("=> Keine Aenderung, kein Refresh.")
        return
    x, y, w, h = rect
    print(f"=> PARTIAL REFRESH: x={x} y={y} w={w} h={h}")
    epd.display_Partial(x, y, w, h)
    gc.collect()

# ==========================================
# APPLIKATIONS-SCHLEIFE
# ==========================================
print("> inital full refresh")
do_full_refresh()

try:
    while True:
        current_time_ms = time.ticks_ms()
        
        # 1. Prüfen, ob NEUE BLE-Daten da sind
        if ble_update_flag:
            ble_update_flag = False
            
            if new_ble_data == last_processed_payload:
                continue
                
            last_processed_payload = new_ble_data
            last_ble_rx_ms = current_time_ms
            last_minute_tick = current_time_ms 
            
            print("\n--- NEUES BLE PAKET EMPFANGEN ---")
            print(f"raw: {new_ble_data}")
            
            if len(new_ble_data) < 15:
                print("FEHLER: Paket zu kurz!")
                continue

            temp_hour  = new_ble_data[0]
            temp_min   = new_ble_data[1]
            temp_day   = new_ble_data[2]
            temp_month = new_ble_data[3]
            temp_year  = struct.unpack('<H', new_ble_data[4:6])[0]

            if not (0 <= temp_hour <= 23) or not (0 <= temp_min <= 59) or \
               not (1 <= temp_day <= 31) or not (1 <= temp_month <= 12) or \
               not (2024 <= temp_year <= 2100):
                print(f"FEHLER: Unplausible Zeit empfangen. Paket verworfen!")
                continue

            current_hour  = temp_hour
            current_min   = temp_min
            current_day   = temp_day
            current_month = temp_month
            current_year  = temp_year

            time_str = f"{current_hour:02d} {current_min:02d}"
            date_str = f"{current_day:02d}.{current_month:02d}.{current_year}"
            
            n_pots = new_ble_data[6]
            if n_pots > 4:
                continue
            
            kannen_payload = new_ble_data[7:15]
            temp_coffee_pots = []
            daten_sind_valide = True
            
            for i in range(0, 8, 2):
                raw_kann_bytes = kannen_payload[i:i+2]
                val = struct.unpack('<H', raw_kann_bytes)[0]
                
                fill        = (val >> 0) & 0x07
                batt        = (val >> 3) & 0x01
                conn        = (val >> 4) & 0x01
                is_brewing  = (val >> 5) & 0x01
                steam_level = (val >> 6) & 0x03
                age_mins    = (val >> 8) & 0xFF
                
                if fill > 6:
                    print(f"FEHLER: Unplausible Daten Kanne {i//2 + 1}. Paket verworfen!")
                    daten_sind_valide = False
                    break
                
                temp_coffee_pots.append({
                    'fill':        fill,
                    'batt':        batt,
                    'conn':        conn,
                    'is_brewing':  is_brewing,
                    'steam_level': steam_level,
                    'age_mins':    age_mins
                })
            
            if daten_sind_valide and len(temp_coffee_pots) == 4:
                coffee_pots_data = temp_coffee_pots
                last_update_time = f"{date_str} {time_str} Uhr"
                needs_display_update = True

        # 2. Autonome Uhr: Taktet alle 60 Sekunden weiter
        elif time.ticks_diff(current_time_ms, last_minute_tick) >= 60000:
            last_minute_tick = current_time_ms
            current_min += 1
            if current_min >= 60:
                current_min = 0
                current_hour = (current_hour + 1) % 24
                print(f"Volle Stunde ({current_hour:02d}:00) - Führe Display-Wartung durch!")
            
            needs_display_update = True

        # 3. Zentrales Display-Rendering
        if needs_display_update:
            needs_display_update = False
            
            time_str = f"{current_hour:02d} {current_min:02d}"
            date_str = f"{current_day:02d}.{current_month:02d}.{current_year}"

            if current_hour >= 20 or current_hour < 6:
                if not is_sleeping:
                    print("Gehe in den Nachtschlaf...")
                    do_full_refresh()
                    epd.sleep()
                    is_sleeping = True
                continue

            if is_sleeping:
                print("Guten Morgen! Wache auf...")
                do_full_refresh()
                is_sleeping = False
                continue
            
            # Alle 30 Minuten Full Refresh
            if current_min % 30 == 0 and last_full_refresh != current_min:
                do_full_refresh()
            else:
                draw_header(time_str, date_str)
                update_display(coffee_pots_data)
                draw_footer(last_update_time)
                do_partial_refresh()
            
        time.sleep(0.1)

except KeyboardInterrupt:
    print("Beendet.")
    epd.sleep()