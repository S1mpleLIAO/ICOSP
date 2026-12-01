<template>
  <div class="silicon" aria-hidden="true">
    <div class="silicon-floor"></div>
    <div v-for="layer in ['base', 'logic', 'cover']" :key="layer" class="wafer" :class="layer">
      <div class="wafer-edge"></div>
      <div class="wafer-face">
        <div class="die-traces"><i v-for="n in 4" :key="n"></i></div>
        <div class="die"><i></i><i></i><i></i></div>
        <span class="screw s1"></span><span class="screw s2"></span><span class="screw s3"></span><span class="screw s4"></span>
      </div>
    </div>
  </div>
</template>
