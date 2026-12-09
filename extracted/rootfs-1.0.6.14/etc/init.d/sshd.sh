# This script is used to run SSH
if [ ! $1 -eq 0 ] && [ ! -f "/var/tmp/dropbear.$2" ]
then
   dropbear -r /etc/rsa_key.priv -E -i $2
elif [  $1 -eq 0 ] && [ -f "/var/tmp/dropbear.$2" ]
   then
      kill -9 `cat /var/tmp/dropbear.$2`
      rm -rf /var/tmp/dropbear.$2
      echo "dropbear.pid  is killed"
elif [ ! -f "/var/tmp/dropbear.$2" ]
   then
      echo "The process already killed"
else
   echo "The process is already running"
fi
