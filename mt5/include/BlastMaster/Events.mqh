//+------------------------------------------------------------------+
//| Events.mqh - el registro de eventos para blast_master (spec 003,  |
//| RF-37; plan 2.4). Lo lee parse_event_logs de                      |
//| tools/execution_channel.py.                                       |
//|                                                                   |
//| Un archivo por dia UTC, events\<yyyymmdd>.log, al que solo se     |
//| agrega. Cada evento es una linea completa terminada en \n:        |
//| at=<UTC>|uid=<unico>|plan=<n>|half=<A|B>|kind=<tipo>|<dato>=...   |
//| blast_master ignora la ultima linea si todavia no tiene el salto. |
//| T66 agrega los eventos de la gestion; este archivo, la escritura. |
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
//| Agrega un evento. half vacio = sin mitad. extra: datos del        |
//| evento (motivo, precio, ...). false si no se pudo escribir.       |
//+------------------------------------------------------------------+
bool BmEmit(const string dir, const string kind, const long plan, const string half, const BmFields &extra)
  {
   datetime now = TimeGMT();
   MqlDateTime t;
   TimeToStruct(now, t);
   string stamp = StringFormat("%04d%02d%02dT%02d%02d%02dZ", t.year, t.mon, t.day, t.hour, t.min, t.sec);
   g_bm_event_counter++;
   string line = "at=" + BmUtcText(now) + "|uid=ea-" + stamp + "-" + IntegerToString((long)GetTickCount64()) + "-" +
                 IntegerToString(g_bm_event_counter);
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

#endif
//+------------------------------------------------------------------+
