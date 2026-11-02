//+------------------------------------------------------------------+
//| Channel.mqh - los archivos del canal con blast_master (spec 003,  |
//| RF-27, RF-37, RF-38, NFR-4; plan 2.4 y 2.6). Es el lado MQL5 de   |
//| tools/execution_channel.py.                                       |
//|                                                                   |
//| La carpeta va en Common\Files, compartida por todas las           |
//| terminales de la PC: BlastMaster\<cuenta>, o BlastMaster\tester   |
//| en el probador de estrategias (plan 2.6). Mismo nombre que        |
//| CHANNEL_ROOT de config/execution.py.                              |
//|                                                                   |
//| Formato de cada mensaje: ASCII, una linea key=value por clave, la |
//| primera version=1 y la ultima checksum=<SHA-256 en hexadecimal>   |
//| de las lineas anteriores, cada una terminada en \n. Se escribe    |
//| entero en un temporal y se renombra encima del anterior: quien    |
//| lo lee nunca ve uno a medias. Al leer, una version desconocida o  |
//| una suma que no coincide hacen que el mensaje no se use.          |
//+------------------------------------------------------------------+
#ifndef BLASTMASTER_CHANNEL_MQH
#define BLASTMASTER_CHANNEL_MQH

const string BM_CHANNEL_ROOT     = "BlastMaster";
const string BM_TESTER_FOLDER    = "tester";
const string BM_LOCK_FILE        = "executor.lock";
const string BM_STATUS_FILE      = "status.txt";
const string BM_SYMBOLS_FILE     = "symbols.txt";
const int    BM_PROTOCOL_VERSION = 1;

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

//+------------------------------------------------------------------+
//| Horas del canal: UTC con zona (2026-11-02T12:45:20Z) y hora del   |
//| servidor sin zona (2026-11-02T14:45:19).                          |
//+------------------------------------------------------------------+
string BmUtcText(const datetime moment)
  {
   MqlDateTime t;
   TimeToStruct(moment, t);
   return(StringFormat("%04d-%02d-%02dT%02d:%02d:%02dZ", t.year, t.mon, t.day, t.hour, t.min, t.sec));
  }

//+------------------------------------------------------------------+
string BmServerText(const datetime moment)
  {
   MqlDateTime t;
   TimeToStruct(moment, t);
   return(StringFormat("%04d-%02d-%02dT%02d:%02d:%02d", t.year, t.mon, t.day, t.hour, t.min, t.sec));
  }

//+------------------------------------------------------------------+
string BmSha256Hex(const string text)
  {
   uchar data[], key[], hash[];
   if(StringLen(text) > 0)
      StringToCharArray(text, data, 0, StringLen(text), CP_UTF8);
   if(CryptEncode(CRYPT_HASH_SHA256, data, key, hash) != 32)
      return("");
   string hex = "";
   for(int i = 0; i < 32; i++)
      hex += StringFormat("%02x", hash[i]);
   return(hex);
  }

//+------------------------------------------------------------------+
//| Una lista de claves y valores, en el orden en que se escriben.    |
//+------------------------------------------------------------------+
struct BmFields
  {
   string            keys[];
   string            values[];
   int               count;
  };

//+------------------------------------------------------------------+
void BmFieldsReset(BmFields &fields)
  {
   fields.count = 0;
  }

//+------------------------------------------------------------------+
void BmAdd(BmFields &fields, const string key, const string value)
  {
   if(fields.count >= ArraySize(fields.keys))
     {
      ArrayResize(fields.keys, fields.count + 64);
      ArrayResize(fields.values, fields.count + 64);
     }
   fields.keys[fields.count] = key;
   fields.values[fields.count] = value;
   fields.count++;
  }

//+------------------------------------------------------------------+
string BmGet(const BmFields &fields, const string key)
  {
   for(int i = 0; i < fields.count; i++)
      if(fields.keys[i] == key)
         return(fields.values[i]);
   return("");
  }

//+------------------------------------------------------------------+
//| El mensaje completo: version, las claves en orden y la suma.      |
//+------------------------------------------------------------------+
string BmEncode(const BmFields &fields)
  {
   string body = "version=" + IntegerToString(BM_PROTOCOL_VERSION) + "\n";
   for(int i = 0; i < fields.count; i++)
      body += fields.keys[i] + "=" + fields.values[i] + "\n";
   return(body + "checksum=" + BmSha256Hex(body) + "\n");
  }

//+------------------------------------------------------------------+
//| Escribe el mensaje entero en un temporal de la misma carpeta y lo |
//| renombra encima del anterior (NFR-4).                             |
//+------------------------------------------------------------------+
bool BmWriteMessage(const string dir, const string name, const BmFields &fields)
  {
   string text = BmEncode(fields);
   string tmp = dir + "\\." + name + ".tmp";
   uchar bytes[];
   int size = StringToCharArray(text, bytes, 0, StringLen(text), CP_UTF8);
   ResetLastError();
   int handle = FileOpen(tmp, FILE_WRITE | FILE_BIN | FILE_COMMON);
   if(handle == INVALID_HANDLE)
      return(false);
   uint written = FileWriteArray(handle, bytes, 0, size);
   FileClose(handle);
   if((int)written != size)
     {
      FileDelete(tmp, FILE_COMMON);
      return(false);
     }
   return(FileMove(tmp, FILE_COMMON, dir + "\\" + name, FILE_COMMON | FILE_REWRITE));
  }

//+------------------------------------------------------------------+
//| Lee un mensaje. false (con el motivo en problem) si no existe, si |
//| esta roto, si la version no es la conocida o si la suma no        |
//| coincide: nunca devuelve uno a medias.                            |
//+------------------------------------------------------------------+
bool BmReadMessage(const string dir, const string name, BmFields &fields, string &problem)
  {
   BmFieldsReset(fields);
   string path = dir + "\\" + name;
   if(!FileIsExist(path, FILE_COMMON))
     {
      problem = "missing";
      return(false);
     }
   int handle = FileOpen(path, FILE_READ | FILE_BIN | FILE_COMMON | FILE_SHARE_READ | FILE_SHARE_WRITE);
   if(handle == INVALID_HANDLE)
     {
      problem = StringFormat("cannot open (error %d)", GetLastError());
      return(false);
     }
   uchar bytes[];
   int read = (int)FileReadArray(handle, bytes, 0, (int)FileSize(handle));
   FileClose(handle);
   string lines[];
   int count = StringSplit(CharArrayToString(bytes, 0, read, CP_UTF8), '\n', lines);
   if(count > 0 && lines[count - 1] == "")
      count--;
   for(int i = 0; i < count; i++)
     {
      int len = StringLen(lines[i]);
      if(len > 0 && StringGetCharacter(lines[i], len - 1) == '\r')
         lines[i] = StringSubstr(lines[i], 0, len - 1);
     }
   if(count < 2 || StringFind(lines[0], "version=") != 0)
     {
      problem = "malformed";
      return(false);
     }
   if(lines[0] != "version=" + IntegerToString(BM_PROTOCOL_VERSION))
     {
      problem = "unsupported_version";
      return(false);
     }
   if(StringFind(lines[count - 1], "checksum=") != 0)
     {
      problem = "malformed";
      return(false);
     }
   string body = "";
   for(int i = 0; i < count - 1; i++)
      body += lines[i] + "\n";
   string expected = StringSubstr(lines[count - 1], 9);
   StringToLower(expected);
   if(expected != BmSha256Hex(body))
     {
      problem = "bad_checksum";
      return(false);
     }
   for(int i = 1; i < count - 1; i++)
     {
      int eq = StringFind(lines[i], "=");
      if(eq <= 0)
        {
         problem = "malformed";
         BmFieldsReset(fields);
         return(false);
        }
      BmAdd(fields, StringSubstr(lines[i], 0, eq), StringSubstr(lines[i], eq + 1));
     }
   problem = "";
   return(true);
  }

#endif
//+------------------------------------------------------------------+
