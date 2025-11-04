#!/usr/bin/env python3
"""
Headless PPE Detection Script - OPTIMIZE EDİLMİŞ VERSYON
Sadece IP kameradan görüntü alır, AI işleme yapar ve MQTT gönderir.
UI yok, sadece konsol çıktısı.
ULTRA HIZLI VE AKICI 
Kural: 1 kişi + helmet + jacket = OPEN
Diğer tüm durumlar = CLOSE
BASIT MQTT: Sadece OPEN gönderir (6s keep-alive ile)
"""

import cv2 
from ultralytics import YOLO 
import time
from datetime import datetime
import paho.mqtt.client as mqtt  # MQTT
import threading # threading ile frame okuma işlemini ayrı bir thread'de yapacağız
import queue # threading ile frame paylaşımı için gerekli çünkü thread-safe queue kullanacağız

class HeadlessPPEDetector: # bu sınıf headless PPE dedektörünü temsil eder
    def __init__(self, debug_mode=False, show_frames=False): # debug_mode ve show_frames parametreleri opsiyonel, varsayılan olarak False
        print("PPE Detector Başlatılıyor...")
        
        # DEBUG AYARLARI
        self.debug_mode = debug_mode # debug modu. True ise performans bilgileri gösterilir
        self.show_frames = show_frames # frame gösterme modu. True ise frame gösterilir
        self.last_fps_time = time.time() # son FPS hesaplama zamanı. Bunu debug için kullanacağız
        self.fps_counter = 0 # FPS sayacı. Bunu debug için kullanacağız
        self.frame_timestamps = []  # Frame zaman damgaları. Bunu debug için kullanacağız. Bu listeyi kullanarak ortalama FPS hesaplayabiliriz
        
        # AI Modelleri yükle
        print("AI modelleri yükleniyor...")
        self.ppe_model = YOLO("best (2).pt")
        self.people_model = YOLO("people_best.pt")
        print("Modeller yüklendi!")
        
        # Kamera bağlantısı
        self.camera_url = "rtsp://admin:Con146248.@172.16.5.7:554/profile2/media.smp"
        self.cap = None # cap değişkeni kamera bağlantısını tutacak
        self.setup_camera() # kamera bağlantısını kur. setup_camera fonksiyonu aşağıda tanımlanacak
        
        # MQTT ayarları
        self.mqtt_client = mqtt.Client()
        self.mqtt_host = "172.16.5.2"
        self.mqtt_port = 1883
        self.mqtt_topic = "test/lol"
        self.setup_mqtt() # setup_mqtt fonksiyonunu çağır. Bu fonksiyon aşağıda tanımlanacak
        
        # BASIT DURUM TAKİBİ (threading yok)
        self.last_status = None # last_status: Son durumu tutar (True=OPEN, False=CLOSE, None=başlangıç)
        self.last_mqtt_time = 0 # son MQTT gönderim zamanı
        self.keepalive_interval = 6.0  # 6 saniye keep-alive
        self.frame_count = 0 # frame sayacı
        self.mqtt_count = 0 # gönderilen MQTT mesaj sayacı
        
        # FPS KONTROLÜ İÇİN ZAMANLAYICI
        self.target_fps = 10  # Hedef FPS (gerçekçi) bu değeri çok yüksek yaparsak CPU kullanımı artar ve AI işleme gecikir. target_fps: hedef FPS değeri yani saniyede kaç frame işlenecek
        self.frame_interval = 1.0 / self.target_fps  # Her frame arasında 100ms bekle. Frame arası süre (0.1s) bu da 10 FPS yapar bunu şu yüzden yapıyoruz: : CPU ve AI işleme sürelerini dengelemek için.
        self.last_frame_time = time.time() # son frame zamanı
        
        # THREADING FRAME READER - ZERO LATENCY
        self.latest_frame = None # en son okunan frame
        self.frame_lock = threading.Lock() # frame kilidi: thread-safe erişim için yani bir thread frame'i okurken diğeri yazamasın diye
        self.frame_reader_active = True # frame okuyucu thread aktif mi
        self.frame_reader_thread = threading.Thread(target=self._continuous_frame_reader, daemon=True) # daemon=True: ana program kapanınca bu thread de kapanır
        self.frame_reader_thread.start() # thread'i başlat
        
        # İLK FRAME'İN GELMESINI BEKLE
        print("Thread başlatıldı, ilk frame bekleniyor...")
        wait_count = 0 # burası sadece debug için
        while self.latest_frame is None and wait_count < 50:  # wait_count < 5 demek 5 saniye max bekle
            time.sleep(0.1) # 0.1 saniye bekle şunun için: thread'in ilk frame'i alması için zaman tanımak lazım
            wait_count += 1
        
        if self.latest_frame is not None: # ilk frame geldiyse
            print("İlk frame thread'den alındı!")
        else:
            print("Thread'den frame alınamadı, direkt okuma moduna geçiliyor")
        
        print("Sistem hazır - ZERO-LATENCY THREADING MODU")
        print("Kural: 1 kişi + kask + yelek = OPEN (6s keep-alive)")  
        print(f"Hedef FPS: {self.target_fps} (her {self.frame_interval:.1f}s)")
        print("🧵 Sürekli frame okuyucu thread hazır")
        if debug_mode:
            print("🔍 DEBUG MODU AÇIK - Performans bilgileri gösterilecek")
        if show_frames:
            print("📺 FRAME GÖSTERME AÇIK - Görüntü penceresi açılacak")
        print("=" * 60)
    
    def setup_camera(self): # self parametresi nedir: bu sınıfın örneğini temsil eder
        """Kamera bağlantısını kur - GSTREAMER ZERO-LATENCY"""
        try:
            print(f"IP kameraya bağlanılıyor: {self.camera_url}")
            
            # GStreamer pipeline - ZERO LATENCY
            gst_pipeline = (
                f"rtspsrc location={self.camera_url} latency=0 buffer-mode=0 ! "
                "rtph264depay ! h264parse ! avdec_h264 ! "
                "videoscale ! video/x-raw,width=320,height=240 ! "
                "videoconvert ! appsink drop=true max-buffers=1"
            )
            
            print("🎯 SIFIR GECİKME: GStreamer pipeline kullanılıyor...")
            self.cap = cv2.VideoCapture(gst_pipeline, cv2.CAP_GSTREAMER)
            
            if self.cap.isOpened(): # 
                print("✅ GStreamer ZERO-LATENCY bağlantısı başarılı!")
                self.camera_type = "IP-GStreamer"
            else:
                print("⚠️ GStreamer başarısız, FFmpeg'e geçiliyor...")
                # FALLBACK: FFmpeg ile ultra düşük buffer
                self.cap = cv2.VideoCapture(self.camera_url, cv2.CAP_FFMPEG)
                
                if self.cap.isOpened():
                    # ULTRA AGRESIF FFmpeg AYARLARI
                    self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 0)  # Buffer tamamen kapat
                    self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 320)   # Küçük boyut
                    self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 240)  # Küçük boyut  
                    self.cap.set(cv2.CAP_PROP_FPS, 15)  # Düşük FPS
                    
                    print("🎥 FFmpeg ultra düşük gecikme ayarları uygulandı")
                    self.camera_type = "IP-FFmpeg"
                else:
                    raise Exception("FFmpeg de başarısız!")
                
                # BUFFER TEMİZLEME - İlk frame'leri at
                print("Buffer temizleme: İlk frame'ler atılıyor...")
                for i in range(3):  # Daha az, daha hızlı
                    ret, _ = self.cap.read()
                    if ret:
                        print(f"Frame {i+1} atıldı")
                
                # Kamera durumunu kontrol et
                actual_width = self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)
                actual_height = self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
                actual_fps = self.cap.get(cv2.CAP_PROP_FPS)
                
                print(f"✅ ZERO-LATENCY kamera hazır!")
                print(f"   Boyut: {actual_width}x{actual_height}")
                print(f"   FPS: {actual_fps}")
                print(f"   Tip: {self.camera_type}")
                
        except Exception as e:
            print(f"❌ IP kamera hatası: {e}")
            print("🔄 Webcam'e geçiliyor...")
            
            self.cap = cv2.VideoCapture(0)
            if self.cap.isOpened():
                self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                
                print("✅ Webcam bağlantısı başarılı!")
                self.camera_type = "Webcam"
            else:
                raise Exception("❌ Hiçbir kamera bulunamadı!")
    
    def setup_mqtt(self):
        """MQTT bağlantısını kur"""
        try:
            def on_connect(client, userdata, flags, rc): # bağlantı durumu için callback fonksiyonu 
                if rc == 0: # bağlantı başarılıysa. rc 0 ise bağlantı başarılı demektir
                    print("MQTT broker'a bağlandı!")
                else:
                    print(f" MQTT bağlantı hatası! Kod: {rc}")
            
            def on_disconnect(client, userdata, rc): # bağlantı kesilme durumu için callback fonksiyonu
                print("MQTT bağlantısı kesildi!")
            
            self.mqtt_client.on_connect = on_connect
            self.mqtt_client.on_disconnect = on_disconnect
            
            print(f"MQTT broker'a bağlanılıyor: {self.mqtt_host}:{self.mqtt_port}")
            self.mqtt_client.connect(self.mqtt_host, self.mqtt_port, 60)
            self.mqtt_client.loop_start() # asenkron loop başlat. bu fonksiyon arka planda sürekli çalışır ve bağlantıyı yönetir bu hazır bir fonksiyon
            
        except Exception as e:
            print(f" MQTT kurulum hatası: {e}")
    
    def _continuous_frame_reader(self):
        """SÜREKLI FRAME OKUYUCU - BUFFER HIÇBIR ZAMAN DOLMAZ"""
        print("🧵 Frame okuyucu thread başladı...")
        failed_reads = 0
        frame_count = 0
        
        while self.frame_reader_active:
            try:
                if self.cap is None or not self.cap.isOpened(): # kamera bağlantısı yoksa 
                    print("❌ Thread: Kamera bağlantısı kesildi")
                    time.sleep(0.1)
                    continue
                    
                ret, frame = self.cap.read()
                if ret and frame is not None:
                    # EN SON FRAME'İ GÜVENLİ ŞEKİLDE KAYDET
                    with self.frame_lock:
                        self.latest_frame = frame.copy()
                    failed_reads = 0  # Başarılı okuma, sayacı sıfırla
                    frame_count += 1
                    
                    # İlk frame'de bilgi ver
                    if frame_count == 1:
                        print(f"✅ Thread: İlk frame yakalandı ({frame.shape})")
                else:
                    failed_reads += 1
                    if failed_reads > 20:  # Daha toleranslı
                        print(f"⚠️ Thread: Frame okuma sorunlu ({failed_reads} başarısız)")
                        time.sleep(0.05)  # Biraz daha bekle
                    
            except Exception as e:
                failed_reads += 1
                if failed_reads % 10 == 0:  # Her 10 hatada bir yazdır
                    print(f"❌ Thread frame hatası: {e}")
                time.sleep(0.01)
                
        print("🧵 Frame okuyucu thread kapatıldı")
    
    def get_latest_frame(self):
        """EN GÜNCEL FRAME'İ AL - THREAD SAFE"""
        with self.frame_lock:
            if self.latest_frame is not None:
                return True, self.latest_frame.copy()
            else:
                return False, None
    
    def count_people(self, frame):
        """Kişi sayısını hesapla - YÜKSEK DOĞRULUK + HIZLI"""
        tiny_frame = cv2.resize(frame, (128, 96))  # Daha da küçük
        results = self.people_model(tiny_frame, verbose=False, conf=0.6, imgsz=128)  # Yüksek threshold
        
        count = 0
        if len(results) > 0 and len(results[0].boxes) > 0:
            for box in results[0].boxes:
                if float(box.conf[0]) > 0.6:  # Yüksek threshold - az false positive
                    count += 1
        return count
    
    def check_ppe(self, frame):
        """PPE kontrolü - YÜKSEK DOĞRULUK + HIZLI"""
        small_frame = cv2.resize(frame, (256, 256))  # Daha küçük
        results = self.ppe_model(small_frame, verbose=False, conf=0.7, imgsz=256)  # Yüksek threshold
        
        detected = []
        if len(results) > 0 and len(results[0].boxes) > 0:
            for box in results[0].boxes:
                if float(box.conf[0]) > 0.7:  # Yüksek threshold - çok az false positive
                    class_id = int(box.cls[0])
                    class_name = self.ppe_model.names[class_id].lower()
                    detected.append(class_name)
        
        # PPE kontrolü - Daha esnek kriterler
        has_helmet = any('protective helmet' in cls or 'helmet' in cls or 'hard hat' in cls for cls in detected)
        has_vest = any('jacket' in cls or 'vest' in cls or 'safety vest' in cls or 'hi-vis' in cls or 'reflective' in cls for cls in detected)
        
        # Debug için - hangi PPE'ler tespit edildiğini göster
        if self.debug_mode and detected:
            print(f"   🔍 TÜM PPE TESPİTLER: {detected}")
            print(f"   👷 Kask: {has_helmet} | 🦺 Yelek: {has_vest}")
        
        return has_helmet and has_vest, detected
    
    def send_mqtt(self, reason=""):
        """MQTT OPEN mesajı gönder - BASIT"""
        try:
            result = self.mqtt_client.publish(self.mqtt_topic, "open")
            if result.rc == mqtt.MQTT_ERR_SUCCESS:
                self.mqtt_count += 1
                self.last_mqtt_time = time.time()
                print(f"📡 MQTT #{self.mqtt_count}: 🟢 OPEN gönderildi! ({reason})")
                return True
        except Exception as e:
            print(f"MQTT hata: {e}")
        return False
    
    def run(self):
        """Ana döngü - DEBUG VE PERFORMANS TAKİBİ"""
        print("HEADLESS PPE Detector başladı...")
        print("Kural: 1 kişi + kask + yelek = OPEN (6s keep-alive)")
        if not self.show_frames:
            print("Görüntü almadan sadece konsol çıktısı!")
        print("-" * 60)
        
        frame_read_times = []  # Frame okuma sürelerini takip et
        ai_process_times = []  # AI işlem sürelerini takip et
        failed_reads = 0  # Başarısız frame okuma sayısı
        
        while True:
            # EN GÜNCEL FRAME'İ AL - THREADING + FALLBACK
            frame_capture_time = time.time()
            frame_start = time.time()
            ret, frame = self.get_latest_frame()  # Threading'den al
            
            # FALLBACK: Thread'den alamazsa direkt kameradan oku
            if not ret or frame is None:
                ret, frame = self.cap.read()  # Direkt okuma
                if self.debug_mode and failed_reads == 0:
                    print(f"🔄 Thread yerine direkt kamera okuması yapılıyor")
            
            frame_read_time = time.time() - frame_start
            
            if not ret or frame is None:
                failed_reads += 1
                if self.debug_mode:
                    print(f"❌ Hiçbir yöntemle frame alınamadı! (Toplam hata: {failed_reads})")
                time.sleep(0.01)  # Çok kısa bekleme
                continue
            
            self.frame_count += 1
            current_time = time.time()
            
            # FPS KONTROLÜ - Çok hızlı işlemiyoruz
            time_since_last = current_time - self.last_frame_time
            if time_since_last < self.frame_interval:
                sleep_time = self.frame_interval - time_since_last
                time.sleep(sleep_time)
                if self.debug_mode:
                    print(f"   ⏸️ FPS kontrolü: {sleep_time*1000:.0f}ms bekletildi")
            
            self.last_frame_time = time.time()
            
            # GECIKME ÖLÇÜMÜ - Frame yaşını hesapla
            frame_age = current_time - frame_capture_time
            self.frame_timestamps.append(frame_age)
            if len(self.frame_timestamps) > 50:
                self.frame_timestamps.pop(0)
            
            # Frame okuma süresini kaydet
            frame_read_times.append(frame_read_time)
            if len(frame_read_times) > 100:  # Son 100 frame'i tut
                frame_read_times.pop(0)
            
            # FPS hesapla
            self.fps_counter += 1
            if current_time - self.last_fps_time >= 5.0:  # Her 5 saniyede FPS yazdır
                actual_fps = self.fps_counter / (current_time - self.last_fps_time)
                avg_frame_read = sum(frame_read_times) / len(frame_read_times) if frame_read_times else 0
                avg_ai_process = sum(ai_process_times) / len(ai_process_times) if ai_process_times else 0
                
                # GECİKME ANALİZİ
                avg_frame_age = sum(self.frame_timestamps) / len(self.frame_timestamps) if self.frame_timestamps else 0
                max_frame_age = max(self.frame_timestamps) if self.frame_timestamps else 0
                
                if self.debug_mode:
                    print(f"📊 PERFORMANS:")
                    print(f"   🎥 FPS: {actual_fps:.1f} | Kamera: {self.camera_type}")
                    print(f"   ⏱️  Frame okuma: {avg_frame_read*1000:.0f}ms | AI işleme: {avg_ai_process*1000:.0f}ms")
                    print(f"   🐌 GECİKME: Ortalama {avg_frame_age*1000:.0f}ms | Max {max_frame_age*1000:.0f}ms")
                    
                    if avg_frame_age > 0.5:  # 500ms üzeri gecikme
                        print(f"   ⚠️  UYARI: Yüksek gecikme tespit edildi!")
                
                self.fps_counter = 0
                self.last_fps_time = current_time
            
            # ULTRA HAFIF Görüntü gösterimi
            if self.show_frames:
                # Çok küçük boyut - kasmaması için
                tiny_display = cv2.resize(frame, (240, 180))
                
                # Basit bilgiler ekle
                fps_text = f'FPS:{self.fps_counter/5:.0f}'
                cv2.putText(tiny_display, fps_text, (5, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
                
                # Durum göster
                if hasattr(self, 'last_status') and self.last_status is not None:
                    status_text = "OPEN" if self.last_status else "CLOSE"
                    color = (0, 255, 0) if self.last_status else (0, 0, 255)
                    cv2.putText(tiny_display, status_text, (5, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2) # 0.7 
                
                cv2.imshow('REAL-TIME PPE Monitor', tiny_display)
            
            # HER 2. FRAME'DE AI çalıştır (threading ile daha sık)
            if self.frame_count % 2 == 0:  # 3'ten 2'ye düştü
                ai_start = time.time()
                
                # BUFFER TEMİZLEME ARTIK GEREKSİZ - Thread sürekli en yeni frame'i alıyor
                if self.debug_mode:
                    print(f"   � Thread'den en güncel frame alındı")
                
                # 1. Kişi sayısı - HIZLI
                people_start = time.time()
                person_count = self.count_people(frame)
                people_time = time.time() - people_start
                
                # 2. PPE kontrolü - HIZLI
                ppe_start = time.time()
                if person_count == 1:
                    ppe_ok, detected = self.check_ppe(frame)
                    current_status = ppe_ok
                    if ppe_ok:
                        reason = f"1 kişi + tam PPE ({', '.join(detected[:2])})"
                    else:
                        reason = "1 kişi ama eksik PPE"
                else:
                    current_status = False
                    detected = []
                    if person_count == 0:
                        reason = "Kişi yok"
                    else:
                        reason = f"{person_count} kişi (1'den fazla)"
                
                ppe_time = time.time() - ppe_start
                total_ai_time = time.time() - ai_start
                
                # AI işlem süresini kaydet
                ai_process_times.append(total_ai_time)
                if len(ai_process_times) > 50:  # Son 50 AI işlemi tut
                    ai_process_times.pop(0)
                
                # 3. MQTT kontrolü - SADECE OPEN
                if current_status == True:  # OPEN durumu
                    # İlk kez OPEN veya 6 saniye geçti mi?
                    if (self.last_status != True or 
                        current_time - self.last_mqtt_time >= self.keepalive_interval):
                        
                        if self.last_status != True:
                            self.send_mqtt("İlk OPEN")
                        else:
                            self.send_mqtt("Keep-alive")
                
                self.last_status = current_status
                
                # Konsola yazdır
                timestamp = datetime.now().strftime("%H:%M:%S")
                status_icon = "🟢" if current_status else "🔴"
                person_icon = "👤" if person_count == 1 else f"👥{person_count}" if person_count > 1 else "❌"
                
                # Normal log
                print(f"[{timestamp}] {person_icon} Kişi: {person_count} | {status_icon} {reason}")
                
                # Debug bilgileri
                if self.debug_mode:
                    print(f"   ⏱️  AI Süreler: Kişi={people_time*1000:.0f}ms, PPE={ppe_time*1000:.0f}ms, Toplam={total_ai_time*1000:.0f}ms")
                    print(f"   📡 Frame okuma: {frame_read_time*1000:.0f}ms | Frame #{self.frame_count}")
                
                # PPE detayları
                if detected:
                    print(f"   Tespit edilen PPE: {', '.join(detected)}")
            
            # KEYBOARD INPUT YOK - Headless Mode (Ctrl+C ile çıkış)
            # cv2.waitKey() Windows'ta GUI sorunu yaratıyor
        
        self.cleanup()

    def cleanup(self):
        """Temizlik işlemleri"""
        print("Temizlik yapılıyor...")
        
        # FRAME READER THREAD'İ DURDUR
        self.frame_reader_active = False
        if hasattr(self, 'frame_reader_thread') and self.frame_reader_thread.is_alive():
            print("🧵 Frame okuyucu thread kapatılıyor...")
            self.frame_reader_thread.join(timeout=2.0)
            print("🧵 Thread kapatıldı")
        
        if self.cap:
            self.cap.release()
            print("Kamera serbest bırakıldı")
        
        try:
            self.mqtt_client.loop_stop()
            self.mqtt_client.disconnect()
            print("MQTT bağlantısı kapatıldı")
        except:
            pass
        
        cv2.destroyAllWindows()
        print(f"Toplam MQTT mesaj: {self.mqtt_count}")
        print("Headless PPE Detector kapatıldı")

def main():
    """Ana fonksiyon"""
    import sys
    
    # Komut satırı argümanlarını kontrol et
    debug_mode = "--debug" in sys.argv or "-d" in sys.argv
    show_frames = "--show" in sys.argv or "-s" in sys.argv
    
    if "--help" in sys.argv or "-h" in sys.argv:
        print("HEADLESS PPE DETECTOR - Kullanım:")
        print("python headless_ppe.py [seçenekler]")
        print("")
        print("Seçenekler:")
        print("  --debug, -d    : Debug modu (performans bilgileri)")
        print("  --show, -s     : Frame gösterimi (görüntü penceresi)")
        print("  --help, -h     : Bu yardım mesajı")
        print("")
        print("Çalışırken tuşlar:")
        print("  q              : Çıkış")
        print("  d              : Debug modu aç/kapat")
        print("  f              : Frame gösterimi aç/kapat")
        return
    
    try:
        detector = HeadlessPPEDetector(debug_mode=debug_mode, show_frames=show_frames)
        detector.run()
    except Exception as e:
        print(f"❌ Kritik hata: {e}")
        print("🔧 Çözüm önerileri:")
        print("   1. Model dosyalarını kontrol edin (best (2).pt, people_best.pt)")
        print("   2. IP kamera bağlantısını kontrol edin")
        print("   3. MQTT broker erişimini kontrol edin")
        print("   4. Debug modu ile çalıştırın: python headless_ppe.py --debug")
        print("   5. Frame gösterimi ile test edin: python headless_ppe.py --show")

if __name__ == "__main__":
    main()





"""
# 0.2 threshold:
results = model(frame, conf=0.2)  # Model: "100 obje buldum, 80'ini döndüreyim"

# 0.7 threshold: 
results = model(frame, conf=0.7)  # Model: "100 obje buldum, 10'unu döndüreyim"

# 0.2 threshold sonrası:
for box in results[0].boxes:  # 80 kutu döngüsü
    if float(box.conf[0]) > 0.2:  # 80 kez kontrol
        class_id = int(box.cls[0])    # 80 kez çeviri
        class_name = model.names[class_id] # 80 kez arama

# 0.7 threshold sonrası:  
for box in results[0].boxes:  # 10 kutu döngüsü
    if float(box.conf[0]) > 0.7:  # 10 kez kontrol  
        class_id = int(box.cls[0])    # 10 kez çeviri
        class_name = model.names[class_id] # 10 kez arama

"""