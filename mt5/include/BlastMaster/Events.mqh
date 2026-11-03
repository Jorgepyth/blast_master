//+------------------------------------------------------------------+
//| Events.mqh - el registro de eventos para blast_master (spec 003,  |
//| RF-37; plan 2.4). Lo lee parse_event_logs de                      |
//| tools/execution_channel.py.                                       |
//|                                                                   |
//| Un archivo por dia UTC, events\<yyyymmdd>.log, al que solo se     |
//| agrega. Cada evento es una linea completa terminada en \n:        |
//| at=<UTC>|uid=<unico>|plan=<n>|half=<A|B>|kind=<tipo>|<dato>=...   |
//| blast_master ignora la ultima linea si todavia no tiene el salto. |
//| Un hecho de la cuenta (un cierre) lleva un uid fijo (T66).        |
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
//| Agrega un evento con su hora UTC (0 = ahora) y su identificador   |
//| (vacio = uno nuevo; un cierre lleva la hora de su transaccion).   |
//| Uno fijo (por ejemplo, el de una transaccion) deja que el hecho   |
//| se vuelva a anunciar sin duplicarse: blast_master descarta el uid |
//| repetido (T66). half vacio = sin mitad. extra: datos del evento   |
//| (motivo, precio, ...). false si no se pudo escribir.              |
//+------------------------------------------------------------------+
bool BmEmitUid(const string dir, const datetime at_utc, const string uid, const string kind, const long plan,
               const string half, const BmFields &extra)
  {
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

   string folder = dir + "\\" + BM_EVENTS_DIR;
   FolderCreate(folder, FILE_COMMON);
   string path = folder + "\\" + StringFormat("%04d%02d%02d.log", t.year, t.mon, t.day);
   int handle = FileOpen(path, FILE_READ | FILE_WRITE | FILE_BIN | FILE_COMMON | FILE_SHARE_READ);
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
//| Agrega un evento con un identificador nuevo.                      |
//+------------------------------------------------------------------+
bool BmEmit(const string dir, const string kind, const long plan, const string half, const BmFields &extra)
  {
   return(BmEmitUid(dir, 0, "", kind, plan, half, extra));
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

#endif
//+------------------------------------------------------------------+
