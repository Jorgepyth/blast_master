//+------------------------------------------------------------------+
//| Events.mqh - el registro de eventos para blast_master (spec 003,  |
//| RF-37; plan 2.4). Lo lee parse_event_logs de                      |
//| tools/execution_channel.py.                                       |
//|                                                                   |
//| Un archivo por dia UTC, events\<yyyymmdd>.log, al que solo se     |
//| agrega. Cada evento es una linea completa terminada en \n:        |
//| at=<UTC>|uid=<unico>|plan=<n>|half=<A|B>|kind=<tipo>|<dato>=...   |
//| blast_master ignora la ultima linea si todavia no tiene el salto. |
//| Un hecho de la cuenta (una transaccion) lleva un uid fijo (T66).  |
//+------------------------------------------------------------------+
#ifndef BLASTMASTER_EVENTS_MQH
#define BLASTMASTER_EVENTS_MQH

#include "Channel.mqh"

const string BM_EVENTS_DIR = "events";

int g_bm_event_counter = 0;

//+------------------------------------------------------------------+
//| Un valor apto para una linea de eventos: ASCII imprimible, sin    |
//| la barra que separa los campos.                                   |
//+------------------------------------------------------------------+
string BmEventValue(const string text)
  {
   string out = text;
   for(int i = 0; i < StringLen(out); i++)
     {
      ushort c = StringGetCharacter(out, i);
      if(c < 32 || c > 126 || c == '|')
         StringSetCharacter(out, i, '/');
     }
   return(out);
  }

//+------------------------------------------------------------------+
//| Lo anunciado con uid fijo (una transaccion, un cambio a mano) y   |
//| lo que espera en la cola de reintento (T76a). Un evento que no se |
//| pudo escribir (el archivo ocupado por un instante) no se pierde:  |
//| queda en la cola y se reintenta cada segundo (BmFlushEvents). Si  |
//| el programa se reinicia con la cola llena, lo que era un hecho de |
//| la cuenta (entradas y cierres) vuelve a salir del historial con   |
//| el mismo uid (Trade.mqh), y blast_master descarta el repetido.    |
//+------------------------------------------------------------------+
string g_bm_reported[];
int    g_bm_reported_count = 0;
string g_bm_queue_days[];
string g_bm_queue_lines[];
string g_bm_queue_uids[];
int    g_bm_queue_count = 0;
ulong  g_bm_queue_warned_ms = 0;
// Solo probador (T76a): las proximas N escrituras fallan, y con drop_queue la cola se descarta, como si el programa
// se hubiera reiniciado con eventos sin escribir.
int    g_bm_tester_event_failures = 0;
bool   g_bm_tester_drop_queue = false;

bool BmWasReported(const string uid)
  {
   for(int i = 0; i < g_bm_reported_count; i++)
      if(g_bm_reported[i] == uid)
         return(true);
   for(int i = 0; i < g_bm_queue_count; i++)
      if(g_bm_queue_uids[i] == uid)
         return(true);
   return(false);
  }

void BmMarkReported(const string uid)
  {
   ArrayResize(g_bm_reported, g_bm_reported_count + 1);
   g_bm_reported[g_bm_reported_count++] = uid;
  }

//+------------------------------------------------------------------+
//| Agrega una linea completa a events\<dia>.log. false si no se      |
//| pudo abrir o escribir.                                            |
//+------------------------------------------------------------------+
bool BmAppendLine(const string dir, const string day, const string line)
  {
   if(g_bm_tester_event_failures > 0)
     {
      g_bm_tester_event_failures--;
      return(false);
     }
   string folder = dir + "\\" + BM_EVENTS_DIR;
   FolderCreate(folder, FILE_COMMON);
   int handle = FileOpen(folder + "\\" + day + ".log", FILE_READ | FILE_WRITE | FILE_BIN | FILE_COMMON | FILE_SHARE_READ);
   if(handle == INVALID_HANDLE)
      return(false);
   FileSeek(handle, 0, SEEK_END);
   uchar bytes[];
   int size = StringToCharArray(line, bytes, 0, StringLen(line), CP_UTF8);
   uint written = FileWriteArray(handle, bytes, 0, size);
   FileClose(handle);
   return((int)written == size);
  }

//+------------------------------------------------------------------+
//| Agrega un evento con su hora UTC (0 = ahora) y su identificador   |
//| (vacio = uno nuevo; un hecho de la cuenta lleva el uid fijo de su |
//| transaccion y la hora de esta). Si no se puede escribir, queda en |
//| la cola y se reintenta; devuelve true solo si ya quedo escrito.   |
//| half vacio = sin mitad. extra: datos del evento (motivo, ...).    |
//+------------------------------------------------------------------+
bool BmEmitUid(const string dir, const datetime at_utc, const string uid, const string kind, const long plan,
               const string half, const BmFields &extra)
  {
   if(uid != "" && BmWasReported(uid))
      return(true);                           // ya escrito, o esperando en la cola
   datetime now = at_utc == 0 ? TimeGMT() : at_utc;
   MqlDateTime t;
   TimeToStruct(now, t);
   string id = uid;
   if(id == "")
     {
      g_bm_event_counter++;
      id = "ea-" + StringFormat("%04d%02d%02dT%02d%02d%02dZ", t.year, t.mon, t.day, t.hour, t.min, t.sec) + "-" +
           IntegerToString((long)GetTickCount64()) + "-" + IntegerToString(g_bm_event_counter);
     }
   string line = "at=" + BmUtcText(now) + "|uid=" + id;
   if(plan > 0)
      line += "|plan=" + IntegerToString(plan);
   if(half != "")
      line += "|half=" + half;
   line += "|kind=" + kind;
   for(int i = 0; i < extra.count; i++)
      line += "|" + extra.keys[i] + "=" + BmEventValue(extra.values[i]);
   line += "\n";
   string day = StringFormat("%04d%02d%02d", t.year, t.mon, t.day);
   if(BmAppendLine(dir, day, line))
     {
      if(uid != "")
         BmMarkReported(uid);
      return(true);
     }
   if(g_bm_tester_drop_queue)
     {
      PrintFormat("BlastMasterExecutor: event %s not written and dropped (tester, T76a)", id);
      return(false);
     }
   ArrayResize(g_bm_queue_days, g_bm_queue_count + 1);
   ArrayResize(g_bm_queue_lines, g_bm_queue_count + 1);
   ArrayResize(g_bm_queue_uids, g_bm_queue_count + 1);
   g_bm_queue_days[g_bm_queue_count] = day;
   g_bm_queue_lines[g_bm_queue_count] = line;
   g_bm_queue_uids[g_bm_queue_count++] = uid;
   PrintFormat("BlastMasterExecutor: event %s could not be written: queued, retried every second", id);
   return(false);
  }

//+------------------------------------------------------------------+
//| Agrega un evento con un identificador nuevo.                      |
//+------------------------------------------------------------------+
bool BmEmit(const string dir, const string kind, const long plan, const string half, const BmFields &extra)
  {
   return(BmEmitUid(dir, 0, "", kind, plan, half, extra));
  }

//+------------------------------------------------------------------+
//| Cada segundo: reintenta lo que esta en la cola, en orden. Avisa a |
//| lo sumo una vez por minuto si algo sigue sin poder escribirse.    |
//+------------------------------------------------------------------+
void BmFlushEvents(const string dir)
  {
   if(g_bm_queue_count == 0)
      return;
   int kept = 0;
   for(int i = 0; i < g_bm_queue_count; i++)
     {
      if(BmAppendLine(dir, g_bm_queue_days[i], g_bm_queue_lines[i]))
        {
         if(g_bm_queue_uids[i] != "")
            BmMarkReported(g_bm_queue_uids[i]);
         continue;
        }
      g_bm_queue_days[kept] = g_bm_queue_days[i];
      g_bm_queue_lines[kept] = g_bm_queue_lines[i];
      g_bm_queue_uids[kept++] = g_bm_queue_uids[i];
     }
   int written = g_bm_queue_count - kept;
   g_bm_queue_count = kept;
   if(written > 0)
      PrintFormat("BlastMasterExecutor: %d queued events written, %d still waiting", written, kept);
   else
      if(kept > 0)
        {
         ulong now = GetTickCount64();
         if(g_bm_queue_warned_ms == 0 || now - g_bm_queue_warned_ms >= 60000)
           {
            g_bm_queue_warned_ms = now;
            PrintFormat("BlastMasterExecutor: %d events cannot be written to the channel yet", kept);
           }
        }
  }

//+------------------------------------------------------------------+
//| Los identificadores fijos ya escritos en events\ que empiezan con |
//| prefix (al arrancar: asi no se vuelve a anunciar lo ya anunciado  |
//| antes de un reinicio).                                            |
//+------------------------------------------------------------------+
int BmLoggedUids(const string dir, const string prefix, string &uids[])
  {
   ArrayResize(uids, 0);
   int count = 0;
   string name;
   long search = FileFindFirst(dir + "\\" + BM_EVENTS_DIR + "\\*.log", name, FILE_COMMON);
   if(search == INVALID_HANDLE)
      return(0);
   do
     {
      int handle = FileOpen(dir + "\\" + BM_EVENTS_DIR + "\\" + name,
                            FILE_READ | FILE_BIN | FILE_COMMON | FILE_SHARE_READ | FILE_SHARE_WRITE);
      if(handle == INVALID_HANDLE)
         continue;
      uchar bytes[];
      FileReadArray(handle, bytes, 0, (int)FileSize(handle));
      FileClose(handle);
      string text = CharArrayToString(bytes, 0, WHOLE_ARRAY, CP_UTF8);
      string key = "|uid=" + prefix;
      int at = StringFind(text, key);
      while(at >= 0)
        {
         int from = at + 5;
         int to = StringFind(text, "|", from);
         if(to < 0)
            break;
         ArrayResize(uids, count + 1);
         uids[count++] = StringSubstr(text, from, to - from);
         at = StringFind(text, key, to);
        }
     }
   while(FileFindNext(search, name));
   FileFindClose(search);
   return(count);
  }

//+------------------------------------------------------------------+
//| Al arrancar: carga los uid fijos ya escritos (transacciones y     |
//| cambios a mano), para no volver a anunciarlos.                    |
//+------------------------------------------------------------------+
void BmLoadReported(const string dir)
  {
   g_bm_reported_count = 0;
   ArrayResize(g_bm_reported, 0);
   string found[];
   string prefixes[2] = {"ea-deal-", "ea-mod-"};
   for(int p = 0; p < 2; p++)
     {
      int n = BmLoggedUids(dir, prefixes[p], found);
      for(int i = 0; i < n; i++)
         if(!BmWasReported(found[i]))
            BmMarkReported(found[i]);
     }
  }

#endif
//+------------------------------------------------------------------+
