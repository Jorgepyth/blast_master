//+------------------------------------------------------------------+
//| Channel.mqh - la carpeta del canal y el candado de una sola copia |
//| (spec 003, RF-27; plan 2.4 y 2.6). T60 a T62 agregan la lectura y |
//| la escritura de los archivos key=value.                           |
//|                                                                   |
//| La carpeta va en Common\Files, compartida por todas las           |
//| terminales de la PC: BlastMaster\<cuenta>, o BlastMaster\tester   |
//| en el probador de estrategias (plan 2.6). Mismo nombre que        |
//| CHANNEL_ROOT de config/execution.py.                              |
//+------------------------------------------------------------------+
#ifndef BLASTMASTER_CHANNEL_MQH
#define BLASTMASTER_CHANNEL_MQH

const string BM_CHANNEL_ROOT  = "BlastMaster";
const string BM_TESTER_FOLDER = "tester";
const string BM_LOCK_FILE     = "executor.lock";

//+------------------------------------------------------------------+
string BmChannelDir(const long login)
  {
   if(MQLInfoInteger(MQL_TESTER))
      return(BM_CHANNEL_ROOT + "\\" + BM_TESTER_FOLDER);
   return(BM_CHANNEL_ROOT + "\\" + IntegerToString(login));
  }

//+------------------------------------------------------------------+
//| Abre el candado sin compartirlo: mientras esta copia lo tenga     |
//| abierto, otra copia (en otro grafico o en otra terminal de la     |
//| misma PC) no lo puede abrir. Windows lo suelta solo si la         |
//| terminal se cierra o se cae. Devuelve INVALID_HANDLE si otra      |
//| copia lo tiene.                                                   |
//+------------------------------------------------------------------+
int BmLockAcquire(const string dir, const long chart_id)
  {
   FolderCreate(BM_CHANNEL_ROOT, FILE_COMMON);
   FolderCreate(dir, FILE_COMMON);
   ResetLastError();
   int handle = FileOpen(dir + "\\" + BM_LOCK_FILE, FILE_WRITE | FILE_BIN | FILE_COMMON);
   if(handle == INVALID_HANDLE)
      return(INVALID_HANDLE);
   FileWriteString(handle, StringFormat("chart=%I64d started=%s\r\n", chart_id,
                                        TimeToString(TimeGMT(), TIME_DATE | TIME_SECONDS)));
   FileFlush(handle);
   return(handle);
  }

//+------------------------------------------------------------------+
void BmLockRelease(int &handle)
  {
   if(handle != INVALID_HANDLE)
     {
      FileClose(handle);
      handle = INVALID_HANDLE;
     }
  }

#endif
//+------------------------------------------------------------------+
