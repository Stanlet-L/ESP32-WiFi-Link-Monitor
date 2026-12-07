        self.assertIsNone(result['timeout_rate_pct'])
        self.assertIsNone(result['mean_rtt_ms'])
        self.assertEqual(result['not_reached_probes'],5)


class IntegrationTests(unittest.TestCase):
    def test_mock_udp(self):
        stop=threading.Event()
        errors=[]
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as server, tempfile.TemporaryDirectory() as tmp:
            server.bind(('127.0.0.1',0)); server.settimeout(.05)
            def mock():
                try:
                    while not stop.is_set():
                        try: data,source=server.recvfrom(65535)
                        except socket.timeout: continue
                        ver,kind,flags,sid,seq,*metrics=WIRE.unpack(data)
                        assert (ver,kind,flags)==(1,1,0) and metrics==[0]*5
                        response=WIRE.pack(1,2,1,sid,seq,-65,6,seq*1000000,seq*1000000+100,0)
                        if seq==0:
                            server.sendto(b'invalid',source)
                            server.sendto(response,source); server.sendto(response,source)
                        elif seq==1:
                            time.sleep(.20) # 150 ms deadline, late within 350 ms interval
                            server.sendto(response,source); server.sendto(response,source)
                        elif seq==2:
                            pass
                        elif seq==3:
                            server.sendto(WIRE.pack(1,2,0,sid,seq,0,0,3000000,3000100,1),source)
                        elif seq==4:
                            server.sendto(response[:4]+(sid^1).to_bytes(8,'big')+response[12:],source)
                            server.sendto(WIRE.pack(1,2,1,sid,seq,-65,6,4000000,4000100,1),source)
                except Exception as exc: errors.append(exc)
            thread=threading.Thread(target=mock,daemon=True); thread.start()
            out=Path(tmp)/'run'
            try:
                proc=subprocess.run([sys.executable,str(CLIENT/'client.py'),'127.0.0.1','--port',str(server.getsockname()[1]),'--count','5','--interval','.35','--timeout','.15','--drain','.1','--output',str(out),'--no-plots'],capture_output=True,text=True,timeout=10)
                self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
                s=json.loads((out/'summary.json').read_text())
                self.assertEqual((s['success'],s['timeout'],s['max_consecutive_timeouts'],s['variation_pairs']),(3,2,2,1))
                self.assertEqual(s['timeout_rate_pct'],40)
                self.assertEqual(s['response_events'],{'invalid':2,'accepted':3,'duplicate':2,'late':1})
                self.assertEqual(s['missing_ap_info_successes'],1)
                self.assertEqual(s['disconnect_full_run_delta'],1)
                with (out/'probes.csv').open() as f: rows=list(csv.DictReader(f))
                self.assertEqual(rows[3]['rssi_dbm'],'')
                self.assertEqual(rows[1]['status'],'timeout')
                before=(out/'summary.json').read_bytes()
                subprocess.run([sys.executable,str(CLIENT/'analysis.py'),str(out),'--no-plots'],check=True,capture_output=True)
                self.assertEqual(before,(out/'summary.json').read_bytes())
                try: import matplotlib
                except ImportError: pass
                else:
                    subprocess.run([sys.executable,str(CLIENT/'analysis.py'),str(out)],check=True,capture_output=True,timeout=30)
                    for name in ['rtt.png','rssi.png','processing.png','outcomes.png']:
                        self.assertGreater((out/name).stat().st_size,1000)
            finally:
                stop.set(); thread.join(1)
            self.assertFalse(errors,errors)


if __name__=='__main__': unittest.main()
